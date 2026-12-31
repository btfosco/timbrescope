'use strict';
// The window's core: the API, formatting, the client-side store and the action registry. Every change the window
// makes goes through the app's HTTP API (docs/api.md); the window holds no state of its own that matters.
window.QA = (() => {
  const QA = {};
  const meta = document.querySelector('meta[name="qa403-token"]');
  QA.token = meta ? meta.getAttribute('content') : '';

  // -- the API ----------------------------------------------------------------------------------------------------------
  // (an Undo, Defaults, a preset or a setup on its way: which settings it moves is known once it has answered)
  QA.moving = 0;
  // Every request that changes the settings goes out in its turn, in the order the person made them, and so does what starts a run,
  // stores the settings, or opens or closes a project: sent once the one before it is answered or has failed, since the app answers in
  // threads and two sent together may be applied either way round. One that is not answered in TURN_MS holds up the others no longer.
  // Nothing else waits, a Stop least of all. What waits behind a change that failed, or that was not answered in time, is not sent, as
  // it was asked for with that change made: the person is told. A Stop takes the starts that wait out of the queue, with nothing said
  const CHANGES = /^(PATCH \/api\/v1\/(settings|project)|POST \/api\/v1\/(settings\/\w+|setup|presets\/[^/]+\/apply|generator-reference))$/;
  const STARTS = /^POST \/api\/v1\/(run|repeat|live\/start|recipes\/[^/]+\/run)$/;
  const STOPS = /^POST \/api\/v1\/(jobs\/[^/]+\/cancel|live\/stop|outputs\/off|hookup\/revoke|dac\/release|disconnect|analyzer\/characterise\/prepare)$/;
  // (the rest of what takes a turn, with how the line starts that says it was not sent)
  const AFTER = [[/^POST \/api\/v1\/(run|repeat)$/, 'The run was not started'], [/^POST \/api\/v1\/live\/start$/, 'Continuous mode was not started'],
    [/^POST \/api\/v1\/check$/, 'The hookup was not confirmed'],      // (no request: a sheet opened with Check hookup, QA.overtaken)
    [/^POST \/api\/v1\/recipes\/[^/]+\/run$/, 'The sequence was not started'], [/^PUT \/api\/v1\/presets\/[^/]+$/, 'The preset was not saved'],
    [/^POST \/api\/v1\/setup\/export$/, 'The project settings were not exported'], [/^POST \/api\/v1\/project\/export$/, 'The project was not exported'],
    [/^POST \/api\/v1\/project\/save-as$/, 'The copy of the project was not saved'], [/^POST \/api\/v1\/project\/close$/, 'The project was not closed'],
    [/^DELETE \/api\/v1\/project$/, 'The project was not moved to the Trash'], [/^POST \/api\/v1\/projects$/, 'The new project was not created'],
    [/^POST \/api\/v1\/projects\/open$/, 'The project was not opened'], [/^POST \/api\/v1\/projects\/import$/, 'The project was not imported']];
  // (it answers once its file is written, which may take minutes, and changes nothing: it takes its turn, and holds up nothing)
  const LONG = /^POST \/api\/v1\/project\/export$/;
  QA.TURN_MS = 30000;
  let inQueue = false;                                           // whether the settings change just asked for is in the queue (written)
  let queue = [], busy = null, stops = 0, lost = 0, cause = '', tellLost, whenLost;        // busy: the one that was sent and is not answered yet
  const lostAgain = () => { whenLost = new Promise((r) => { tellLost = r; }); };
  lostAgain();
  const wordsOf = (what) => (AFTER.find((x) => x[0].test(what)) || [])[1];
  const notSent = (what) => ({ status: 0, code: 'not_sent', message: wordsOf(what) + ' because ' + cause });
  const STOPPED = { status: 0, code: 'stopped', quiet: true, message: 'Stopped before it started.' };
  const takeOut = (which, why) => { const out = queue.filter(which).map((q) => [q, why(q)]); queue = queue.filter((q) => !which(q)); if (out.length) setTimeout(() => out.forEach(([q, e]) => q.no(e)), 0); };
  const lose = (e) => {
    const said = e && String(e.message || e).replace(/^(\w+)\.(\w+):\s*/, (all, g, k) => { const f = (((QA.S.schema || {}).groups || {})[g] || {})[k]; return f && f.label ? f.label + ': ' : ''; });
    cause = e ? 'an earlier settings change failed. ' + said.charAt(0).toUpperCase() + said.slice(1) + (/[.!?]$/.test(said) ? '' : '.')
      : 'the app did not answer an earlier settings change within ' + QA.TURN_MS / 1000 + ' s. Check the settings, then try again.';
    lost += 1; tellLost(); lostAgain();
    takeOut((q) => !q.change, (q) => notSent(q.what));       // (said after the change's own refusal, so that this line stays)
  };
  const nextTurn = () => {
    while (!busy && queue.length) {
      const q = queue.shift(), p = q.send();
      p.then(q.ok, q.no);
      if (LONG.test(q.what)) continue;
      busy = q;
      const free = () => { busy = null; q.over(); nextTurn(); };
      let late = false;
      const t = setTimeout(() => { late = true; if (q.change) lose(null); free(); }, QA.TURN_MS);
      // (a change answered after its time: the state read again, as it may have been made after the ones sent since)
      const over = (e) => { if (!late) { clearTimeout(t); if (e && q.change) lose(e); free(); } else if (q.change) QA.get('/api/v1/state').then((st) => { if (QA.S.server && st.rev >= QA.S.server.rev) QA.applyState(st); }).catch((x) => QA.report('state', x)); };
      p.then(() => over(null), (e) => over(e || {}));
    }
  };
  const inTurn = (what, send) => {
    if (STOPS.test(what)) { stops += 1; takeOut((q) => STARTS.test(q.what), () => STOPPED); }
    if (!CHANGES.test(what) && !wordsOf(what)) return send();
    return new Promise((ok, no) => {
      const q = { what, send, ok, no, change: CHANGES.test(what), over: () => {} };
      if (q.change) { inQueue = true; counted(new Promise((r) => { q.over = r; })); }       // (under way until answered, or its time is up)
      queue.push(q);
      nextTurn();
    });
  };
  // What is asked for before its request can be made (Run reads the hookup first, the close of a project waits for the changes under
  // way): `pressed` as it is pressed, and `overtaken` before the request, which gives why it is not to be sent any more, or null
  QA.pressed = () => ({ stops, lost, whenLost });
  QA.overtaken = (at, what) => (at.stops !== stops && STARTS.test(what) ? STOPPED : at.lost !== lost ? notSent(what) : null);
  QA.api = (method, path, body) => {
    const p = inTurn(method + ' ' + path, () => ask(method, path, body));
    if (method === 'POST' && /^\/api\/v1\/(settings\/|setup$|presets\/.*\/apply$)/.test(path)) { QA.moving += 1; const done = () => { QA.moving -= 1; }; p.then(done, done); }
    return p;
  };
  const ask = async (method, path, body) => {
    const opts = { method, headers: { Authorization: 'Bearer ' + QA.token } };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    let r;
    try { r = await fetch(path, opts); } catch (e) { throw { status: 0, code: 'unreachable', message: 'The app stopped answering: ' + e }; }
    const ctype = r.headers.get('Content-Type') || '';
    const data = ctype.indexOf('json') >= 0 ? await r.json() : null;
    if (!r.ok) {
      const err = (data && data.error) || {};
      throw { status: r.status, code: err.code || 'http_' + r.status, message: err.message || r.statusText, detail: err };
    }
    if (method !== 'GET' && /\/api\/v1\/(runs|trash|project)/.test(path)) QA.S.allRuns = null;     // a run named, noted, deleted, restored, brought in
    return data;
  };
  // Every run of the open project, oldest first. The state carries the latest 60 (it is sent whole on every change); once
  // a project holds more, the rest are fetched from GET /runs, and again when the count or the newest run changes or a
  // run is changed from this window. Until they arrive, the latest 60 stand in.
  QA.runs = () => {
    const st = QA.S.server;
    if (!st) return [];
    const latest = st.runs || [], total = (st.session && st.session.runs) || 0;
    if (total <= latest.length) return latest;
    const key = [(st.session && st.session.path) || '', total, latest.length ? latest[latest.length - 1].id : ''].join('|');
    const c = QA.S.allRuns;
    if (!c || (c.key !== key && c.loading !== key)) {
      QA.S.allRuns = { key: c ? c.key : null, list: c ? c.list : null, loading: key };
      QA.get('/api/v1/runs').then((r) => { if (QA.S.allRuns && QA.S.allRuns.loading === key) { QA.S.allRuns = { key, list: r.runs || [] }; QA.render(); } }).catch(() => { QA.S.allRuns = null; });
    }
    const have = QA.S.allRuns && QA.S.allRuns.list;
    if (!have) return latest;
    const fresh = {};
    latest.forEach((r) => { fresh[r.id] = r; });                 // the state's copy of a run is the newer one
    const older = have.filter((r) => !fresh[r.id] && (!latest.length || r.id < latest[0].id));
    return older.concat(latest);
  };
  // (an object in the query, a sequence's levels, goes as JSON: a choice named "1" and a value of 1 stay two things)
  QA.get = (p, q) => QA.api('GET', p + (q ? '?' + new URLSearchParams(Object.keys(q).map((k) => [k, q[k] && typeof q[k] === 'object' ? JSON.stringify(q[k]) : q[k]])).toString() : ''));
  // a file from the API as a blob (a WAV to play), with the gain header beside it
  QA.blob = async (path) => {
    let r;
    try { r = await fetch(path, { headers: { Authorization: 'Bearer ' + QA.token } }); } catch (e) { throw { status: 0, code: 'unreachable', message: 'The app stopped answering: ' + e }; }
    if (!r.ok) { let err = {}; try { err = ((await r.json()) || {}).error || {}; } catch (e) { err = {}; } throw { status: r.status, code: err.code || 'http_' + r.status, message: err.message || r.statusText }; }
    return { blob: await r.blob(), gainDb: r.headers.get('X-Gain-Db') };
  };
  QA.post = (p, b) => QA.api('POST', p, b || {});
  QA.patch = (p, b) => QA.api('PATCH', p, b);
  QA.put = (p, b) => QA.api('PUT', p, b);
  QA.del = (p, b) => QA.api('DELETE', p, b);

  // -- formatting ---------------------------------------------------------------------------------------------------------
  // (the one rounding rule, QA.fig's and app.figs': a tie to the even digit, nought unsigned, 0 to 20 decimals)
  QA.m = (v, dp) => (v === null || v === undefined || v === '' || !isFinite(v) ? '—' : QA.fig.fixed(+v, dp, false));
  QA.sg = (v, dp) => (v === null || v === undefined || v === '' || !isFinite(v) ? '—' : QA.fig.fixed(+v, dp, true));
  // What a level sweep is drawn against: 'gen' (dBV at the device), 'dbv' (dBV out), 'V' or 'W' (log). As set: the way
  // the levels were set. Watts without a load fall back to volts.
  QA.tvlAxis = (res, choice) => {
    const d = res && res.drive;
    const x = { 'Generator level': 'gen', 'Output level': 'dbv', 'Output volts': 'V', 'Output watts': 'W' }[choice] || (d ? d.unit : 'gen');
    return x === 'W' && !(res && res.loadOhms) ? 'V' : x;
  };
  // n significant figures in plain decimals, however small: toPrecision turns to exponent notation below a millionth (4.0e-7)
  QA.plain = (x, n) => { if (x === null || x === undefined || !isFinite(x)) return '—'; if (x === 0) return (0).toFixed(Math.max(0, n - 1)); return Number(x).toFixed(Math.min(100, Math.max(0, n - 1 - Math.floor(Math.log10(Math.abs(x)))))); };
  // a bound's percentage, rounded outward at the places it is printed to ("<": up), never inside the bound in dB
  QA.pctBound = (db, sign) => {
    if (db === null || db === undefined || !isFinite(db)) return '—';
    const p = 100 * Math.pow(10, db / 20), n = p < 0.001 ? Math.max(0, 1 - Math.floor(Math.log10(Math.abs(p)))) : p < 0.01 ? 5 : p < 1 ? 4 : 2, k = Math.pow(10, n);
    return ((sign === '>' ? Math.floor(p * k + 1e-9) : Math.ceil(p * k - 1e-9)) / k).toFixed(n) + ' %';
  };
  QA.pct = (db) => { if (db === null || db === undefined || !isFinite(db)) return '—'; const p = 100 * Math.pow(10, db / 20); return (p < 0.001 ? QA.plain(p, 2) : p < 0.01 ? p.toFixed(5) : p < 1 ? p.toFixed(4) : p.toFixed(2)) + ' %'; };
  QA.hz = (f) => (f === null || f === undefined || !isFinite(f) ? '—' : f >= 10000 ? (f / 1000).toFixed(2) + ' kHz' : f >= 1000 ? (f / 1000).toFixed(3) + ' kHz' : f.toFixed(1) + ' Hz');
  QA.hzColumn = (fs) => {
    const ok = (f) => f !== null && f !== undefined && isFinite(f), kdp = (fs || []).some((f) => ok(f) && f >= 1000 && f < 10000) ? 3 : 2;
    return (f) => (!ok(f) ? '—' : f >= 1000 ? (f / 1000).toFixed(kdp) + ' kHz' : f.toFixed(1) + ' Hz');
  };
  QA.hzShort = (f) => (f === null || f === undefined || !isFinite(f) ? '—' : f >= 1000 ? (Math.round(f / 10) / 100) + ' kHz' : (Math.round(f * 10) / 10) + ' Hz');
  QA.volts = (dbv) => { if (dbv === null || dbv === undefined || !isFinite(dbv)) return '—'; const v = Math.pow(10, dbv / 20); return v >= 1 ? v.toFixed(3) + ' V' : v >= 0.001 ? (v * 1000).toFixed(1) + ' mV' : (v * 1e6).toFixed(2) + ' µV'; };
  QA.ohms = (r) => (r >= 1e6 ? +(r / 1e6).toPrecision(4) + ' MΩ' : r >= 1000 ? +(r / 1000).toPrecision(4) + ' kΩ' : +(+r).toPrecision(4) + ' Ω');       // 22000 as 22 kΩ
  QA.secs = (t) => (t < 1 ? Math.round(t * 1000) + ' ms' : t < 10 ? t.toFixed(2) + ' s' : t < 120 ? t.toFixed(1) + ' s' : (t / 60).toFixed(1) + ' min');
  QA.kpts = (n) => (n >= 1048576 ? (n / 1048576) + 'M' : (n / 1024) + 'k');
  // Words a narrow cell wraps: a number kept with the unit after it ("at 1 W" never breaks as "at 1" / "W")
  // A figure and its unit kept on one line where they are written (a tile's note, a table's cell): the pair in a span
  // that doesn't wrap, the words themselves unchanged. `html` is already escaped; a match starts only at a number's
  // first digit, so a long run of digits is read once.
  const FIG_UNIT = /(?<![\d.,])[−+\-]?\d[\d.,]*(?:e[−-]?\d+)? (?:[kMmµunp]?(?:Hz|Ω|W|V|dB(?:V|u|r|c|FS|A|rG)?|s|A|bits?|ppm)|%|°)(?![A-Za-z])/g;
  // (all: a unit of several words or a density whole too, as a result card's name and signal need it: "0 dB SA-CD", "12 nV/√Hz")
  const FIG_UNIT_ALL = /(?<![\d.,])[−+\-]?\d[\d.,]*(?:e[−-]?\d+)? (?:dB SA-CD|dB FS peak|dB\(V\/FS\)|[mµnp]?V\/√Hz|[kMmµunp]?(?:Hz|Ω|W|V|dB(?:V|u|r|c|FS|A|rG)?|s|A|bits?|ppm)|%|°)(?![A-Za-z])/g;
  // (and a count of points with its prefix: "64k points" never parts as "64k" / "points")
  const FIG_COUNT = /(?<![\d.,])\d[\d.,]*[kM] points\b/g;
  QA.keepUnits = (html, all) => String(html).replace(all ? FIG_UNIT_ALL : FIG_UNIT, (x) => `<span class="nw">${x.replace(/^-(?=\d)/, '−')}</span>`).replace(FIG_COUNT, (x) => `<span class="nw">${x}</span>`);
  // A stored setting value whose own words carry a standard's clause, as the window names it (the value is kept)
  QA.CHOICE_WORDS = { 'Signal modulation (6.4.4)': 'Signal modulation', 'Low-level noise modulation (6.4.5)': 'Low-level noise modulation' };
  QA.choiceWord = (v) => QA.CHOICE_WORDS[v] || String(v);
  // What Run does on a page: once, or until stopped (live readings where the page reads live, else run after run, the
  // last kept). Pages that can do both show the choice as a pressed or unpressed Until stopped beside Run; the
  // window remembers it per page. Live pages start pressed, as Run on them always went live.
  // Whether a version is earlier than the one running ("0.12.0" before "0.17.1"): a run saved by it says so
  QA.olderVersion = (v) => {
    const now = ((QA.S.server || {}).app || {}).version, n = (x) => String(x || '').split('.').map((y) => parseInt(y, 10));
    if (!v || !now) return false;
    const a = n(v), b = n(now);
    for (let i = 0; i < 3; i++) { if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) < (b[i] || 0); }
    return false;
  };
  QA.runWays = (page) => {
    const live = (page === 'thd' || page === 'noise') && !QA.dacRun(page, QA.settings());
    return live ? 'live' : QA.REPEAT(page) ? 'repeat' : '';
  };
  QA.runsUntilStopped = (page) => {
    const w = QA.runWays(page), own = (QA.S.ui.untilStopped || {})[page];
    return !!w && (own === undefined ? w === 'live' : !!own);
  };
  // A sweep's graph views as the window names them (the setting keeps its value)
  QA.VIEW_WORDS = { 'THD+N': 'THD+N and THD', 'Output level': 'DUT output level', 'THD, normalised': 'THD, response-corrected', 'Harmonics, normalised': 'Harmonics, response-corrected' };
  // a run's words as it kept them, with a true minus sign before a figure (as the tiles print it): "−21.2 dB"
  QA.minus = (s) => String(s === null || s === undefined ? '' : s).replace(/(^|[^\w.\-])-(?=\d)/g, '$1−');
  // A title and the (i) after it: the title's last word (a figure with its unit, where it ends in one) and the (i) kept
  // together on one line, so the (i) is never alone on a line of its own; figures with their units kept whole
  QA.titleInfo = (label, info) => {
    const t = String(label || ''), m = /(?:[−+\-]?\d[\d.,]* )?\S+$/.exec(t), cut = m ? m.index : t.length;
    return QA.keepUnits(QA.esc(t.slice(0, cut))) + `<span class="nw">${QA.esc(t.slice(cut))}${info || ''}</span>`;
  };
  // the pages whose figures and units the window keeps together throughout (QA.unitsAsWritten reads a unit alone on a
  // line there): every page ('*'), but for a page QA.UNITS_NOT_KEPT names as still parting one (none now)
  QA.UNITS_KEPT = ['*'];
  QA.UNITS_NOT_KEPT = [];
  // A path check of a DAC run, by the family the checks' registry gives it (dac.names; its Guide topic check_<family>
  // holds its name, hover line and paragraph): the same name and (i) on the DAC page, on a run's tiles and in its checks.
  // From the name the check carries (dac.model.PATH_CHECKS); a name the registry doesn't know keeps its own words.
  QA.PATH_FAMILY = { readback: 'readback', rate: 'rate', level: 'level', 'word length (toggle)': 'wordlength', 'word length (sub-LSB tone)': 'sublsb',
    'word length (dither)': 'dither', continuity: 'continuity', channels: 'channels', dop: 'dop', 'de-emphasis': 'deemphasis', 'bit for bit': 'bitforbit' };
  QA.pathCheck = (name) => {
    const fam = QA.PATH_FAMILY[name], T = fam && ((QA.S.help || {}).topics || {})['check_' + fam], n = String(name || 'check');
    return { fam: fam || null, topic: T ? 'check_' + fam : null, name: T ? T.title : n.charAt(0).toUpperCase() + n.slice(1) };
  };
  // a run's kept words where the window shows them: the one rule for run words (present.public: no clause numbers, the
  // words the page uses) and a true minus sign before a figure
  // (a retired name in words a run kept, Run history's, the trash's, the log's, a banner's: as the list names it now, QA.termWords)
  QA.keptWords = (s) => QA.minus(QA.present && QA.present.public ? QA.present.plain(QA.present.public(QA.termWords(String(s === null || s === undefined ? '' : s)))) : s);
  QA.unitsWhole = (s) => String(s).replace(/(\d) (?=(?:[kMmµunp]?(?:Hz|Ω|W|V|dB[VurA]?|F|s|A)|%)(?![A-Za-z]))/g, '$1\u00a0');
  // The recipes as the pulldowns list them (the welcome screen, the Project page, the creator): the built-in ones in the
  // order the app gives them, then your own by name. Planned ones are never offered.
  QA.recipeGroups = () => {
    const all = ((QA.S.server && QA.S.server.recipes) || []).filter((r) => r.kind === 'builtin' || r.kind === 'user');
    const own = all.filter((r) => r.kind === 'user').sort((a, b) => String(a.name).toLowerCase().localeCompare(String(b.name).toLowerCase()));
    return { canned: all.filter((r) => r.kind === 'builtin'), own };
  };
  QA.recipeOf = (id) => (id ? ((QA.S.server && QA.S.server.recipes) || []).find((r) => r.id === id && r.kind !== 'planned') || null : null);
  QA.tname = '<span class="tname"><b>Timbre</b><i>scope</i></span>';        // the app's name as the window writes it: one word, two weights
  // The limit curve to draw for a page: the one being edited by hand, if one is, else the project's
  QA.curveNow = (page) => {
    const ed = QA.S.ui.curveEdit;
    if (ed && ed.page === page) {
      const num = (v) => (v === '' || v === null || v === undefined || !isFinite(+v) ? null : +v);
      const pts = ed.points.map((p) => [num(p[0]), num(p[1]), num(p[2])]).filter((p) => p[0] > 0 && (p[1] !== null || p[2] !== null)).sort((a, b) => a[0] - b[0]);
      return pts.length > 1 ? { name: ed.name, points: pts } : null;
    }
    return ((QA.S.server.settings.moreLimits || {}).curves || {})[page] || null;
  };
  QA.num = (s) => parseFloat(String(s).replace('−', '-'));
  // What was typed into a field with a unit, as a number in that unit: 1k, 1 kHz, 100 mV, 0 dBu, 4k7, 500 ms. NaN: not understood.
  QA.parseTyped = (text, unit) => {
    const s = String(text).trim().replace(/−/g, '-').replace(/\s+/g, ' ').replace(',', '.');
    if (s === '') return NaN;
    const r47 = /^(\d+)([kKMRr])(\d+)$/.exec(s);                       // 4k7, 4R7, 1M2
    if (r47 && unit === 'Ω') return parseFloat(r47[1] + '.' + r47[3]) * ({ k: 1e3, K: 1e3, M: 1e6 }[r47[2]] || 1);
    const mt = /^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*([a-zA-ZµμΩ%°]*)$/.exec(s);
    if (!mt) return NaN;
    const v = parseFloat(mt[1]), w = mt[2];
    if (w === '') return v;
    const lw = w.toLowerCase();
    if (unit === 'dBV' || unit === 'V') {
      const volts = lw === 'dbv' ? Math.pow(10, v / 20) : lw === 'dbu' ? 0.7746 * Math.pow(10, v / 20) : /^(v|vrms)$/.test(lw) ? v : /^(mv|m|mvrms)$/.test(lw) && w.charAt(0) === 'm' ? v / 1e3 : /^(µv|μv|uv|µ|u)$/.test(lw) ? v / 1e6 : lw === 'kv' ? v * 1e3 : NaN;
      if (!isFinite(volts)) return lw === 'db' && unit === 'dBV' ? v : NaN;
      return unit === 'V' ? volts : (volts > 0 ? 20 * Math.log10(volts) : NaN);
    }
    if (unit === 'Hz') return lw === 'hz' ? v : (w === 'k' || lw === 'khz') ? v * 1e3 : (w === 'M' || w === 'MHz') ? v * 1e6 : NaN;
    if (unit === 'W') return lw === 'w' ? v : (w === 'm' || w === 'mW') ? v / 1e3 : (lw === 'kw' || w === 'k') ? v * 1e3 : (/^(µw|μw|uw)$/.test(lw)) ? v / 1e6 : NaN;
    if (unit === 'Ω') return /^(ω|ohm|ohms|r)$/.test(lw) ? v : (w === 'k' || w === 'K' || /^k(ω|ohm|ohms)$/.test(lw)) ? v * 1e3 : (w === 'M' || /^M(Ω|ohm|ohms)$/.test(w)) ? v * 1e6 : (w === 'm' || w === 'mΩ') ? v / 1e3 : NaN;
    if (unit === 's') return lw === 's' ? v : lw === 'ms' ? v / 1e3 : (lw === 'min' || lw === 'm') ? v * 60 : lw === 'h' ? v * 3600 : NaN;
    if (unit === 'dB') return lw === 'db' ? v : NaN;
    if (unit === '%') return w === '%' ? v : NaN;
    return lw === unit.toLowerCase() ? v : NaN;
  };
  // The first letter lower-cased when it starts an ordinary word ("The part" → "the part", "A third" → "a third"), never a unit, a symbol or a
  // name in capitals (THD+N, Ω, IN L): for a phrase put after a colon or into a sentence
  QA.lowerFirst = (t) => { const s = String(t || ''); return /^([A-Z][a-z]|A\s)/.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s; };
  QA.esc = (s) => String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // The program's one list of names (app/ui/terms.json, read by app/terms.py too): a setting's hint shown under it
  // where its row has none of its own, and the name a choice of a setting is shown by (its value stays as stored)
  QA.terms = { hint: {}, choice: {}, state: {}, renamed: [], readings: [] };
  QA.setTerms = (doc) => {
    const T = { hint: {}, choice: {}, state: {}, renamed: [], renamedWords: [], lines: {}, say: {}, cards: (doc && doc.cards) || {}, rows: (doc && doc.rows) || {} };
    // (one line for each choice whose name does not say it: a setting's popover shows them, '*' for the choices with no line of
    // their own, under the name `rest`)
    ((doc && doc.choiceLines) || []).forEach((c) => (c.of || []).forEach((gk) => { T.lines[gk] = { lines: c.lines || {}, rest: c.rest || '' }; }));
    ((doc && doc.terms) || []).forEach((e) => {
      if (e.built === false) return;
      // (a setting's explanation and a card's sentence hold whether or not its name is decided, as app/terms.py reads them)
      if (e.kind === 'setting' && e.hint) (e.keys || []).forEach((gk) => { if (!(gk in T.hint)) T.hint[gk] = (e.hintsByKey || {})[gk] || e.hint; });
      // a settings card's sentence: by its title, and by its topic where cards of one title differ
      if (e.kind === 'panel' && e.hint) T.say[e.name] = { hint: e.hint, by: e.hintsByTopic || {} };
      if (e.status === 'not yet decided') return;
      if (e.kind === 'choice') (e.of || []).forEach((gk) => { T.choice[gk + '|' + e.value] = e.name; });
      if (e.kind === 'state' || e.kind === 'button') T.state[e.name] = e.hint || '';
      // a result's, check's or view's retired name, as words a run kept may hold it (app/terms.py, shown_words)
      if (['result', 'check', 'view', 'graph'].indexOf(e.kind) >= 0 && e.status === 'decided' && !e.pattern) (e.was || []).forEach((w) => {
        if (!w || w === e.name || (e.labelOnlyWas || []).indexOf(w) >= 0) return;
        const n = (e.wasAs || {})[w] || e.name;
        if (/\{/.test(n) && !/\{/.test(w)) return;          // (a name with a placeholder for one without: as wasAs says, or not at all)
        T.renamed.push([w, n]);
        // (in words a run kept, a former name of the other sense, "confirmed: Gain held up to the target": left)
        if ((e.wasReversed || []).indexOf(w) < 0) T.renamedWords.push([w, n]);
      });
    });
    T.renamed.sort((a, b) => b[0].length - a[0].length);
    T.renamedWords.sort((a, b) => b[0].length - a[0].length);
    T.readings = [];                                   // a result's readings-table rows renamed: [measurement, before, now]
    ((doc && doc.terms) || []).forEach((e) => {
      if (e.built === false || e.status !== 'decided') return;
      Object.keys(e.readings || {}).forEach((m) => (e.readings[m] || []).forEach((p) => T.readings.push([m, p[0], p[1]])));
    });
    T.failed = !!(doc && doc.failed) || !((doc && doc.terms) || []).length;      // (the self-test fails on it)
    // a panel's former titles, for the fold kept under one (QA.foldAlias): never a title some panel has today
    T.panelWas = {}; T.panelNow = {};
    ((doc && doc.terms) || []).forEach((e) => { if (e.kind === 'panel') T.panelNow[e.name] = 1; });
    ((doc && doc.terms) || []).forEach((e) => {
      if (e.kind !== 'panel' || e.built === false || e.status !== 'decided') return;
      (e.was || []).forEach((w) => { if (w && w !== e.name && !T.panelNow[w]) (T.panelWas[w] = T.panelWas[w] || []).push({ name: e.name, pages: e.pages || [] }); });
    });
    QA.terms = T;
    // (folds kept before the list came: read again under today's titles)
    if (QA.S && QA.S.ui && QA.S.ui.folded) QA.S.ui.folded = Object.keys(QA.S.ui.folded).reduce((o, k) => { o[QA.foldAlias(k)] = QA.S.ui.folded[k]; return o; }, {});
  };
  QA.termHint = (g, k) => QA.terms.hint[g + '.' + k] || '';
  // The one short sentence under a card's title: a settings card's by its title and topic, any other card's by its name on
  // the list (cards); drawn, as the explanations under the settings are, while Show descriptions is on
  QA.cardSay = (title, topic) => { const s = (QA.terms.say || {})[title]; return s ? s.by[topic] || s.hint : ''; };
  QA.showWhy = () => QA.S.ui.why !== false;
  QA.sayLine = (text) => (text && QA.showWhy() ? `<p class="card-say">${QA.keepUnits(QA.esc(text))}</p>` : '');
  QA.cardLine = (name) => QA.sayLine((QA.terms.cards || {})[name]);
  // The switch Show descriptions, the same on every page that has settings (app/ui/help.json, descriptions)
  QA.whySwitch = () => `<span class="why-switch"><button type="button" class="switch" role="switch" aria-checked="${QA.showWhy()}" data-act="descriptions"><span class="switch-track" aria-hidden="true"><i></i></span>Show descriptions</button>${QA.infoBtn('descriptions', 'About Show descriptions')}</span>`;
  // words a run kept (its flags in Run history) with a retired name of a result, check or view put as the list names it
  // now; the presentation's words come mapped already (app/terms.py, shown_words): nothing stored is rewritten
  // ... by the program's one rule (app/terms.py, shown_words; tests/fixtures/shown_names_cases.json runs both): only
  // where it stands as a name, at the start or after ": ", "; ", " · ", followed by the end, ":", ",", ";", " · ", a
  // full stop that ends it or a verdict word; the run's own words (own) set aside; a second pass changes nothing
  const TERM_VERDICTS = ['failed', 'confirmed', 'inconclusive', 'not checked', 'not played', 'not judged'];
  const termPat = (w) => w.split(/(\{\w+\})/).map((x) => (/^\{\w+\}$/.test(x) ? '((?:(?!against)[^,;:·])+?)'
    : x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/['\u2019]/g, "['\u2019]"))).join('');
  const termRx = {}, termLx = {};
  const termFill = (n, got) => { let k = 0; return n.replace(/\{\w+\}/g, () => got[k++] || ''); };
  // a field that holds a name (a reading's label as a run kept it): a retired name it begins with, whole or before its
  // qualifier, as the list names it (app/terms.py, shown_label)
  QA.termLabel = (t) => {
    const text = String(t);
    for (const [w, n] of (QA.terms.renamed || [])) {
      const rx = termLx[w] || (termLx[w] = new RegExp('^' + termPat(w) + '(?=$|,(?!\\d)|[;:(]| · | (?![\\d.]))', 'u'));
      const m = rx.exec(text);
      if (!m) continue;
      let name = termFill(n, m.slice(1));
      if (text.startsWith(name)) continue;          // (a name today that begins with the retired one is already today's)
      const tail = text.slice(m[0].length);
      if (/^(?:,| at | of | \()/.test(tail)) name = name.replace(/\s*\([^()]*\)$/, '');
      const last = name.split(' ').pop();
      if (name.indexOf(' ') >= 0 && new RegExp('^\\s' + last.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\p{L}\\p{N}_-])', 'u').test(tail)) name = name.slice(0, name.lastIndexOf(' '));
      return name + tail;
    }
    return text;
  };
  // a limit rule's reading kept under an earlier name, as today's table names the row (app/terms.py, rule_reading)
  // the row a limit rule kept under `name` reads today, as app/terms.py rule_reading: with `rows` (the run's row
  // names), today's name where such a row exists, else the name as kept where that one does, Noise & hum's bare "SNR"
  // the row "SNR re …" (never re rated output); without, today's name
  QA.termReading = (meas, name, rows) => {
    const text = String(name || '');
    let now = null;
    for (const [m, w, n] of (QA.terms.readings || [])) {
      if (m !== meas) continue;
      const got = new RegExp('^' + termPat(w) + '$', 'u').exec(text);
      if (got) { now = termFill(n, got.slice(1)); break; }
    }
    if (now === null) now = text;
    const alt = QA.termLabel(now);
    if (!rows) return alt;
    for (const x of [now, alt, text]) if (rows.indexOf(x) >= 0) return x;
    if (meas === 'noise' && text.trim() === 'SNR') return rows.find((k) => k.startsWith('SNR re ') && !k.startsWith('SNR re rated output')) || now;
    return now;
  };
  // The row of a readings table a limit rule reads (0.31.0), by the places the app gives each row (GET .../readings
  // `places`, app/limits.py row_addresses): a rule with a place (under, nth) the row of its name under those rows, the
  // nth of them, else the last; a rule without one the row of its name at the top level, the last where several are.
  // -1: none. The same rule as app/limits.py rule_row and the grading (tests/test_window_js.py feeds both the same cases)
  QA.ruleRowIndex = (meas, rule, places) => {
    // (the rows above it as today's table names them, as app/limits.py rule_row: a parent saved under an earlier name)
    const under = JSON.stringify(((rule && rule.under) || []).map((u) => QA.termReading(meas, u))), same = (p) => p && JSON.stringify(p.under || []) === under;
    const placed = !!(rule && ((rule.under && rule.under.length) || (rule.nth !== undefined && rule.nth !== null)));
    const names = (places || []).filter(same).map((p) => p.reading);
    const name = QA.termReading(meas, rule && rule.reading, placed ? names : (places || []).map((p) => (p && !(p.under || []).length ? p.reading : null)).filter((x) => x !== null));
    const hits = [];
    (places || []).forEach((p, i) => { if (same(p) && p.reading === name) hits.push(i); });
    if (!hits.length) return -1;
    if (!placed || rule.nth === undefined || rule.nth === null) return hits[hits.length - 1];
    const at = hits.find((i) => (places[i].nth || 0) === rule.nth);
    return at === undefined ? -1 : at;
  };
  // A row's place in words, for the limits editor's list: the rows it sits under, then its own name, and which of a
  // repeated name it is (the table's own names joined, nothing new)
  QA.placeText = (p) => ((p.under || []).concat([p.reading]).join(' · ') + (p.nth !== undefined && p.nth !== null ? ' · ' + (p.nth + 1) : ''));
  QA.termWords = (t, own) => {
    let text = String(t);
    const kept = [];
    (own || []).filter((x) => typeof x === 'string' && x.length > 1).sort((a, b) => b.length - a.length).forEach((x) => {
      if (text.indexOf(x) >= 0) { text = text.split(x).join('\ue000' + String.fromCharCode(0xE100 + kept.length) + '\ue001'); kept.push(x); }
    });
    (QA.terms.renamedWords || []).forEach(([w, n]) => {
      const rx = termRx[w] || (termRx[w] = new RegExp('(?:^|(?<=: )|(?<=; )|(?<= · ))' + termPat(w) + '(?=$|:|,(?!\\d)|;| · |\\.(?:\\s|$)| (?:' + TERM_VERDICTS.join('|') + ')(?![\\p{L}\\p{N}_-]))', 'gu'));
      text = text.replace(rx, (m, ...rest) => {
        const at = rest[rest.length - 2], all = rest[rest.length - 1], got = rest.slice(0, rest.length - 2);
        let k = 0, name = n.replace(/\{\w+\}/g, () => got[k++] || '');
        const tail = all.slice(at + m.length);
        if (/^(?:,| at | of | \()/.test(tail)) name = name.replace(/\s*\([^()]*\)$/, '');
        const last = name.split(' ').pop();
        if (name.indexOf(' ') >= 0 && new RegExp('^\\s' + last.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\p{L}\\p{N}_-])', 'u').test(tail)) name = name.slice(0, name.lastIndexOf(' '));
        return name;
      });
    });
    return kept.length ? text.replace(/\ue000([\ue100-\ue1ff])\ue001/g, (m, c) => kept[c.charCodeAt(0) - 0xE100]) : text;
  };
  // a state's or a button's hint as the list holds it (Continuous: what pressed and released do)
  QA.termState = (name) => (QA.terms.state || {})[name] || '';
  QA.termChoice = (g, k, v) => { const n = QA.terms.choice[g + '.' + k + '|' + v]; return n === undefined ? String(v) : n; };
  QA.titles = { thd: 'Level & distortion', fr: 'Frequency response', noise: 'Noise & hum', tvf: 'Stepped frequency sweep', tvl: 'Stepped level sweep', zout: 'Output & input impedance', wave: 'Square & triangle response', imd: 'IMD', xtalk: 'Crosstalk sweep', imp: 'Impedance', maxout: 'Maximum output', trend: 'Data logging', cmrr: 'CMRR', pop: 'Switching transients', gen: 'Signal generator', wf: 'Wow & flutter',
    dac: 'DAC: device and path', nmod: 'Noise modulation', oob: 'Out-of-band tests', lowlevel: 'Low-level signals', jtest: 'J-test & jitter', impulse: 'Impulse & step response',
    session: 'Project', analyzer: 'Analyzer', signal: 'Signal path' };
  // the last six measure a DAC fed digital codes (the app's DAC_ONLY): their pages draw the generic result (QA.DAC_ONLY)
  QA.MEAS = ['thd', 'fr', 'noise', 'tvf', 'tvl', 'xtalk', 'zout', 'cmrr', 'wave', 'imd', 'maxout', 'trend', 'pop', 'gen', 'imp', 'wf',
    'dac', 'nmod', 'oob', 'lowlevel', 'jtest', 'impulse'];
  QA.DAC_ONLY = ['dac', 'nmod', 'oob', 'lowlevel', 'jtest', 'impulse'];
  // (of them, those played as a test file alone: the app's DAC_FILES_ONLY)
  QA.DAC_FILES_ONLY = ['impulse'];
  // the app's DAC_CAPABLE and DAC_DIGITAL: these pages play digital codes to a DAC when dac.source is a digital one
  QA.DAC_CAPABLE = ['thd', 'noise', 'tvf', 'tvl', 'xtalk', 'imd', 'trend'];
  QA.DAC_DIGITAL = ['Audio device', 'Test files'];
  // engine.dac_run: whether `meas` plays to a DAC (the analyzer's outputs silent) under the settings S
  QA.dacRun = (meas, S) => QA.DAC_ONLY.indexOf(meas) >= 0
    || (QA.DAC_CAPABLE.indexOf(meas) >= 0 && !!S && !!S.dac && QA.DAC_DIGITAL.indexOf(S.dac.source) >= 0);
  // the Stepped frequency sweep listens to an external source: tvf.source says so and the route is the analyzer's (a
  // digital Signal source plays the tones from the DAC whatever tvf.source holds, as the engine runs it)
  QA.tvfListens = (S) => !!S && !!S.tvf && S.tvf.source === 'Outside source' && !QA.dacRun('tvf', S);
  // a run's analysis mode as a person reads it: the stored value "analysed again" is said "recalculated"
  QA.modeWords = (mode) => (mode === 'analysed again' ? 'recalculated' : mode);
  QA.isGeneric = (r) => !!r && r.generic === 'dac';     // a digital run's generic result (its own tiles and views)
  // dac.model.WORDS: a path check ends in one of these four, exactly [design 6, 12.7]; nothing says "passed"
  // [design 0, rule 2]
  QA.DAC_WORDS = ['confirmed', 'not shown', 'cannot tell', 'failed'];
  QA.isDigital = (S) => !!S && !!S.dac && QA.DAC_DIGITAL.indexOf(S.dac.source) >= 0;
  // The measurements in which the analyzer plays nothing, as the app works them out under the settings in force (GET
  // /state's dac.silent, from engine.needs_tone): the one list, never a copy kept here [design 12.4]
  QA.silent = () => { const d = QA.S.server && QA.S.server.dac; return d && Array.isArray(d.silent) ? d.silent : []; };
  // Python's round(a, dp) as text, a > 0 and dp possibly negative: worked on the double's exact decimal expansion
  // (toFixed is exact to 100 places), half to even on an exact tie, as Python rounds; toPrecision rounds a tie up, so
  // 100.5 read 101 here and 100 in the report. null where the expansion isn't to hand (1e21 and over). The program's own
  // arithmetic, matching Python's documented rounding.
  const roundText = (a, dp) => {
    if (!(a < 1e21) || dp > 99) return null;
    const s = a.toFixed(100), dot = s.indexOf('.'), D = s.slice(0, dot) + s.slice(dot + 1), cut = dot + dp;
    if (cut < 0) return '0';
    const keep = D.slice(0, cut), first = D.charAt(cut), tail = D.slice(cut + 1);
    const odd = +(keep.charAt(keep.length - 1) || '0') % 2 === 1;
    const up = first > '5' || (first === '5' && (/[1-9]/.test(tail) || odd));
    let k = (BigInt(keep || '0') + BigInt(up ? 1 : 0)).toString();
    if (dp <= 0) return k === '0' ? '0' : k + '0'.repeat(-dp);
    k = k.padStart(dp + 1, '0');
    return k.slice(0, k.length - dp) + '.' + k.slice(k.length - dp);
  };
  // A figure to n significant figures (3 unless said), plain decimals, trailing zeros dropped, the minus sign U+2212 and,
  // signed, a plus before a positive one: as dac.text.sig writes it ("−0.5", "+6", "123000"), its ties included
  QA.sig = (v, n, signed) => {
    if (v === null || v === undefined || !isFinite(v)) return '—';
    n = n || 3;
    if (+v === 0) return '0';
    const a = Math.abs(+v), e = Math.floor(Math.log10(a));
    let dp = n - 1 - e, t = roundText(a, dp);
    if (t !== null && +t !== 0 && Math.floor(Math.log10(+t)) > e) t = roundText(a, --dp);      // 9.996 to 3 figures is 10.0, not 10.00
    if (t === null) { const r = Number(a.toPrecision(n)); t = r.toFixed(Math.min(100, Math.max(0, n - 1 - Math.floor(Math.log10(r))))); }
    if (t.indexOf('.') >= 0) t = t.replace(/0+$/, '').replace(/\.$/, '');
    if (+t === 0) return '0';
    return (v < 0 ? '−' : signed ? '+' : '') + t;
  };
  // One way to write a figure: app.figs, line for line (tests/test_figs.py runs one table of cases through both).
  // A figure to dp decimals (0 to 20) rounds to the nearest, a tie to the even digit, or outward for a bound; nought has
  // no sign; 1e21 or more is a dash. A level (dBV, dBu, dBFS ...) carries its sign always, nought none. A pair of
  // channels is brought to the larger's prefix and written at the finer of the places each was written at, never
  // coarser, a bound outward and never to a nought; left as it is where one is not a figure or nought, a reading stands
  // beside a bound, the quantities differ, a text does not read back from its value, one prefix would need more than 4
  // decimals, or a figure would gain more than 3.
  QA.fig = (() => {
    const F = {};
    F.LEVEL_UNITS = ['dBV', 'dBu', 'dBFS', 'dB FS', 'dBr', 'dBW', 'dBqps', 'dB SA-CD', 'dBm'];
    F.PREFIXES = { p: 1e-12, n: 1e-9, 'µ': 1e-6, m: 1e-3, '': 1, k: 1e3, M: 1e6 };
    F.MAX_DP = 20; F.MAX_PREFIX_DP = 4; F.MAX_GAIN = 3;
    const PREFIXED = ['V', 'W', 'Ω', 's', 'Hz', 'A', 'F', 'H'];
    const WAY = { '<': 'up', '≤': 'up', 'at most': 'up', '>': 'down', '≥': 'down', 'at least': 'down' };
    const FIGURE = /^((?:at least|at most|[<>≥≤])\s?)?([+−-]?)(\d+(?:\.(\d+))?)([\s\S]*)$/;
    const ok = (v) => typeof v === 'number' && isFinite(v);
    const esc = (u) => u.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const UNITS_RX = F.LEVEL_UNITS.slice().sort((a, b) => b.length - a.length).map(esc).join('|');
    const NOT_AFTER = '(?!\\s(?:steps?|apart|wide|more|less|higher|lower|above|below|louder|quieter)\\b)';
    const UNIT_END = '(?![\\p{L}\\p{N}_/])';
    // (a space is a space or, in markup, a no-break space's entity)
    // (never after a letter, a digit, a sign, "±" (spaced or not), "Δ", a dash of a range or "/"; in markup a number may
    // stand after a tag or a no-break space, its unit in the next text node, the tags between them passed over)
    const levelRx = (sp, before) => '(?:' + before + ')(\\d+(?:\\.\\d+)?)(?=' + sp + '(?:' + UNITS_RX + ')' + UNIT_END + NOT_AFTER.replace('\\s', sp)
      + '|' + sp + 'to' + sp + '[+−-]?\\d+(?:\\.\\d+)?' + sp + '(?:' + UNITS_RX + ')' + UNIT_END + ')';
    const TAGS = '(?:<[^>]*>)*';
    const LEVEL_IN_TEXT = new RegExp(levelRx('\\s', '(?<![\\p{L}\\p{N}_.+−\\-–±/Δ])(?<!±\\s)'), 'gu');
    const LEVEL_IN_HTML = new RegExp('(<[^>]*>)|' + levelRx(TAGS + '(?:\\s|&nbsp;)' + TAGS, '(?<=&nbsp;)(?<!±&nbsp;)|(?<![\\p{L}\\p{N}_.+−\\-–±/;&Δ])(?<!±\\s)'), 'gu');
    F.isLevel = (unit) => { const u = String(unit || '').trim(); return F.LEVEL_UNITS.some((x) => u === x || u.indexOf(x + ' ') === 0); };
    const dpOf = (dp) => Math.min(Math.max(Number.isFinite(+dp) ? Math.trunc(+dp) : 0, 0), F.MAX_DP);
    // one unit in the last place added to (or taken from) a magnitude's text
    const stepText = (t, dp, more) => {
      let k = BigInt(t.replace('.', '')) + (more ? 1n : -1n);
      if (k < 0n) k = 0n;
      let s = k.toString();
      if (dp <= 0) return s;
      s = s.padStart(dp + 1, '0');
      return s.slice(0, s.length - dp) + '.' + s.slice(s.length - dp);
    };
    // v to dp decimals as text with its sign ('-' for below nought), toward 'up' or 'down' (app.figs._rounded's rule)
    const roundSigned = (v, dp, toward) => {
      let t = roundText(Math.abs(v), dp);
      if (t === null) t = Math.abs(v).toFixed(dp);
      const near = (v < 0 ? -1 : 1) * +t;
      if (toward && near !== v) {
        const up = toward === 'up' && near < v, down = toward === 'down' && near > v;
        if (up || down) t = stepText(t, dp, (v < 0) !== up);           // (up of a negative figure is a smaller magnitude)
      }
      return { neg: v < 0 && +t !== 0, t };
    };
    F.rounded = (v, dp, toward) => { const r = roundSigned(+v, dpOf(dp), toward); return (r.neg ? -1 : 1) * +r.t; };
    F.fixed = (v, dp, signed, toward) => {
      if (!ok(v) || Math.abs(v) >= 1e21) return '—';
      const r = roundSigned(+v, dpOf(dp), toward);
      if (+r.t === 0) return r.t;
      return (r.neg ? '−' : signed ? '+' : '') + r.t;
    };
    F.level = (v, dp, toward) => F.fixed(v, dp, true, toward);
    F.unsignedNought = (text) => String(text).replace(/(^|[\s(<>≤≥])[+−-](0(?:\.0+)?)(?![\d.])/g, '$1$2');
    F.signed = (text) => {
      text = F.unsignedNought(text);
      const m = FIGURE.exec(String(text));
      if (!m || m[2] || +m[3] === 0) return text;
      return (m[1] || '') + '+' + String(text).slice((m[1] || '').length);
    };
    // the words a person typed or named, never changed by a rule of the program's own words: the project's, the device's,
    // each run's name and note, each imported reference's name
    F.userWords = () => {
      const st = (QA.S && QA.S.server) || {}, out = [];
      const add = (x) => { if (typeof x === 'string' && x.trim()) out.push(x.trim()); };
      const s = st.settings || {}, se = s.session || {};
      ['device', 'model', 'tubes', 'operator'].forEach((k) => add(se[k]));
      add(st.project && st.project.name);
      (QA.runs ? QA.runs() : st.runs || []).forEach((r) => { add(r.name); add(r.note); add(r.device); });
      (st.references || []).forEach((r) => add(r.name));
      return out;
    };
    F.signedLevels = (text, keep, rx) => {
      let s = String(text);
      const held = [];
      (keep || F.userWords()).filter((k, i, a) => k && s.indexOf(k) >= 0 && a.indexOf(k) === i).sort((a, b) => b.length - a.length)
        .forEach((k) => { held.push(k); s = s.split(k).join('\u0000' + (held.length - 1) + '\u0000'); });
      s = rx ? s.replace(rx, (all, tag, n) => (tag ? tag : +n === 0 ? n : '+' + n)) : s.replace(LEVEL_IN_TEXT, (all, n) => (+n === 0 ? n : '+' + n));
      return s.replace(/\u0000(\d+)\u0000/g, (all, i) => held[+i]);
    };
    // a line of markup: its words signed, never its tags or attributes
    F.signedHtml = (html, keep) => F.signedLevels(String(html), keep, LEVEL_IN_HTML);
    const splitUnit = (unit) => {
      const u = String(unit || '').trim();
      if (PREFIXED.indexOf(u) >= 0) return ['', u];
      if (u.length >= 2 && Object.prototype.hasOwnProperty.call(F.PREFIXES, u.charAt(0)) && PREFIXED.indexOf(u.slice(1)) >= 0) return [u.charAt(0), u.slice(1)];
      return null;
    };
    const fac = (u) => F.PREFIXES[(splitUnit(u) || [''])[0]];
    F.parse = (text, unit) => {
      const m = FIGURE.exec(String(text === null || text === undefined ? '' : text));
      if (!m) return null;
      const rest = m[5];
      let u = String(unit || ''), gap = '', tail = rest, own = false;
      const lead = /^(\s?)/.exec(rest)[1], after = rest.slice(lead.length);
      const lu = F.LEVEL_UNITS.slice().sort((a, b) => b.length - a.length).find((x) => after.indexOf(x) === 0 && !/[\w/]/.test(after.charAt(x.length)));
      if (lu) { u = lu; gap = lead; tail = after.slice(lu.length); own = true; } else if (rest.trim()) {
        const inner = /^(\s?)([^\s(;,]+)([\s\S]*)$/.exec(rest);
        if (inner && (inner[2] === '%' || !!splitUnit(inner[2]) || /^(dB|ppm)/.test(inner[2]))) { u = inner[2]; gap = inner[1]; tail = inner[3]; own = true; }
      }
      const bound = m[1] || '';
      return { bound, way: WAY[bound.trim()] || null, sign: m[2], num: +m[3] * (m[2] === '−' || m[2] === '-' ? -1 : 1), dp: (m[4] || '').length, unit: u, gap, tail, own };
    };
    const shownOf = (value, p, shown) => {
      if (p.num === 0) return null;
      let x;
      if (ok(shown)) x = +shown;
      else if (ok(value) && value !== 0) {
        // (a unit that takes a prefix may stand a power of 1000 from its value; any other, its text and value are one)
        const e = Math.round(Math.log10(Math.abs(p.num / value)));
        if (splitUnit(p.unit) ? e % 3 !== 0 : e !== 0) return null;
        x = +(value * Math.pow(10, e)).toPrecision(12);
      }
      else return null;
      const half = 0.5 * Math.pow(10, -p.dp) + 1e-9 * Math.max(1, Math.abs(p.num));
      return Math.abs(x - p.num) <= (p.bound ? 2 * half : half) ? x : null;
    };
    const STEP_DP = { dB: 3, '°': 3, ppm: 4, '%': 4 };
    const stepDp = (u) => { u = String(u || '').trim(); if (!u) return null; if (STEP_DP[u] !== undefined) return STEP_DP[u]; if (u.indexOf('dB') === 0) return 3; if (u.indexOf('ppm') === 0) return 4; return null; };
    const plan = (cells) => {
      const got = [];
      for (const c of cells || []) {
        if (!c || typeof c !== 'object') return null;
        const p = F.parse(c.text, c.unit || ''); if (!p) return null;
        const x = shownOf(c.value, p, c.shown); if (x === null) return null;
        got.push([c, p, x]);
      }
      if (got.length < 2) return null;
      if (new Set(got.map((g) => g[1].way)).size > 1 || new Set(got.map((g) => !!g[1].bound)).size > 1) return null;
      const units = Array.from(new Set(got.map((g) => g[1].unit)));
      if (units.length > 1) { const sp = units.map(splitUnit); if (sp.some((s) => !s) || new Set(sp.map((s) => s[1])).size !== 1) return null; }
      if (units.length === 1 && new Set(got.map((g) => g[1].dp)).size === 1) return null;      // (one unit, one place already: as written)
      const big = got.reduce((a, g) => (Math.abs(g[2]) * fac(g[1].unit) > Math.abs(a[2]) * fac(a[1].unit) ? g : a));
      const toU = big[1].unit;
      const places = got.map((g) => g[1].dp + Math.round(Math.log10(fac(toU) / fac(g[1].unit))));
      let dp = Math.max.apply(null, places);
      if (dp < 0 || dp > F.MAX_DP || (units.length > 1 && dp > F.MAX_PREFIX_DP) || dp - Math.min.apply(null, places) > F.MAX_GAIN) return null;
      const sd = stepDp(toU), ownHere = got.filter((g) => g[1].unit === toU).map((g) => g[1].dp);
      if (sd !== null && dp > sd) dp = Math.max.apply(null, [sd].concat(ownHere));
      const out = [];
      for (const [c, p, x] of got) {
        const xt = +(x * fac(p.unit) / fac(toU)).toPrecision(12);
        if (p.way && F.rounded(xt, dp, p.way) === 0) return null;
        const text = p.bound + F.fixed(xt, dp, p.sign === '+' || F.isLevel(toU), p.way || undefined) + (p.own ? p.gap + toU : '') + p.tail;
        out.push([c, text, !p.own && c.unit && c.unit !== toU ? toU : null]);
      }
      if (out.every(([c, text, u]) => text === c.text && u === null)) return null;
      return out;
    };
    F.pair = (cells) => { (plan(cells) || []).forEach(([c, text, u]) => { c.text = text; if (u) c.unit = u; }); };
    F.pairTexts = (texts, values) => { const cells = texts.map((t, i) => ({ text: t, value: values[i] })); F.pair(cells); return cells.map((c) => c.text); };
    F.differ = (a, b) => {
      const pa = F.parse(a, ''), pb = F.parse(b, '');
      if (!pa || !pb) return false;
      const P = plan([{ text: a, value: pa.num, shown: pa.num }, { text: b, value: pb.num, shown: pb.num }]);
      return !!P && P.some((x, i) => x[1] !== [a, b][i]);
    };
    return F;
  })();
  QA.dbuOf = (volts) => (volts > 0 ? 20 * Math.log10(volts / Math.sqrt(0.6)) : NaN);     // 0 dBu: 0.775 V RMS, a milliwatt in 600 Ω; a D/A output in dBu as [AES17 5.5.2, Table 4] recommends
  const finite = (x) => x !== null && x !== undefined && x !== '' && isFinite(x);
  // A DAC's full-scale output, volts RMS of a full-scale sine [design 9.1; AES17 3.12.1]: from the gain its check
  // measured (the −20 dBFS tone's output scaled up 20 dB, in dB(V/FS)) where there is one, else L2 raised by L1's
  // distance under 0 dBFS, which carries whatever compression L1 was found by [AES17 6.2.1] and so is said as such (from 'L1 and L2', L2 the
  // output at L1 [AES17 6.2.6]); null while neither is known
  QA.dacFullScale = (gain, l1, l2) => {
    if (finite(gain)) return { v: Math.pow(10, +gain / 20), from: 'gain' };
    if (finite(l1) && l2 > 0) return { v: l2 * Math.pow(10, -l1 / 20), from: 'L1 and L2' };
    return null;
  };
  // A format as the app names it (app.dacsource.format_words): "PCM 48 kHz 24-bit", "DSD64 (2.8224 MHz) over DoP"
  // [DoP 1.1 §2], and for test files, whose player decides how the DSD travels, and for DSD1024, never sent over DoP, "DSD64 (2.8224 MHz)"
  QA.DOP_MOST_HZ = 1536000;                          // the highest PCM rate that DoP is sent at (dac/sink/base.py DOP_CARRIER_MAX_HZ)
  QA.dacFormat = (d) => {
    if (!d) return '';
    if (d.format === 'DSD') {
      const rate = +d.dsdRate, base = rate % 44100 === 0 ? 44100 : 48000;
      return 'DSD' + Math.floor(rate / base) + ' (' + String(+(rate / 1e6).toFixed(4)) + ' MHz)' + (d.source === 'Test files' || rate / 16 > QA.DOP_MOST_HZ ? '' : ' over ' + (d.transport || 'DoP'));
    }
    return 'PCM ' + String(+(+d.rate / 1000).toFixed(1)) + ' kHz ' + (+d.bits) + '-bit';
  };
  QA.dsdName = (rate) => { const base = rate % 44100 === 0 ? 44100 : 48000; return 'DSD' + Math.floor(rate / base) + (base === 48000 ? ' (48 kHz family)' : ''); };
  // The audio device the dac settings name, as the app lists it (GET /state's dac.devices), or null
  QA.dacDevice = (S) => {
    const d = QA.S.server && QA.S.server.dac, id = S && S.dac ? S.dac.device : '';
    // (the device chosen, from the list; where the list is not to hand, the one the program holds for that choice)
    return (d && (d.devices || []).find((x) => x.id === id)) || (id && d && d.device && d.device.id === id ? d.device : null);
  };
  QA.isThd = (p) => p === 'thd' || p === 'gen';     // the generator's page shows what came back as Level & distortion does
  // 3 significant figures with the prefix chosen after rounding (0.9998 µF reads 1 µF, not 1000 nF), the sign kept as a minus;
  // the figure as QA.sig writes it, ties to even as app.words.si does (1.125 V reads 1.12 V) [design errata E20]
  QA.si = (v, unit) => {
    if (v === null || v === undefined || !isFinite(v)) return '—';
    if (v === 0) return '0 ' + unit;
    const st = [[1, ''], [1e-3, 'm'], [1e-6, 'µ'], [1e-9, 'n'], [1e-12, 'p']];
    let i = st.findIndex(([k]) => Math.abs(v) >= k);
    if (i < 0) i = st.length - 1;
    let t = QA.sig(v / st[i][0], 3);
    if (i > 0 && Math.abs(+t.replace('−', '-')) >= 1000) { i -= 1; t = QA.sig(v / st[i][0], 3); }
    return t + ' ' + st[i][1] + unit;
  };
  QA.REPEAT = (p) => QA.MEAS.indexOf(p) >= 0 && ['thd', 'noise', 'zout', 'cmrr', 'trend', 'pop', 'wf'].indexOf(p) < 0;
  QA.timeOfDay = (iso) => (iso ? String(iso).slice(11, 19) : '');       // an ISO time as the clock read it: 14:02:11
  QA.clock = (s) => { s = Math.round(s); const mm = String(Math.floor(s % 3600 / 60)).padStart(s >= 3600 ? 2 : 1, '0'), ss = String(s % 60).padStart(2, '0'); return (s >= 3600 ? Math.floor(s / 3600) + ':' : '') + mm + ':' + ss; };
  QA.swept = (meas, g) => meas === 'tvl' || (meas === 'imd' && g && g.mode === 'Sweep');
  QA.jobActive = (j) => !!j && (j.state === 'running' || j.state === 'waiting');
  // the DAC check running now (a job whose part in progress is the DAC page's measurement)
  QA.dacCheckRunning = () => { const j = (QA.S.server || {}).job; return QA.jobActive(j) && !!j.progress && j.progress.measurement === 'dac'; };
  // The job that is measuring this page right now, or null: while it is, the page says so and puts the run before away. A repeat's later
  // passes are the same run going on (its last pass stays on show), and live mode is a stream of its own.
  QA.measuring = (page) => {
    const j = QA.S.server && QA.S.server.job;
    if (!QA.jobActive(j) || !j.progress || j.progress.measurement !== page) return null;
    if (j.kind === 'repeat' && j.cycle > 0) return null;
    if (QA.S.live && QA.S.live.measurement === page) return null;
    return j;
  };
  // The run this page is to show has changed and its result hasn't arrived yet (a measurement has just ended, or another run was opened):
  // for that moment the page shows neither. Not between a repeat's passes, where the last pass stays up.
  // A run is on show for the page but its results haven't come yet (the window has just opened the project, and the app
  // reads the run again for it): not "not run", only not here yet
  // ...or they couldn't be read (the app answered with an error): said so, not left "analysing" for as long as that lasts
  QA.fetching = (page) => { const st = QA.S.server; return !!(st && st.current && st.current[page]) && QA.S.results[page] === undefined && !QA.unread(page); };
  QA.unread = (page) => { const st = QA.S.server, cur = st && st.current ? st.current[page] : null; return !!cur && QA.S.results[page] === undefined && (QA.S.resultsFailed || {})[page] === cur; };
  // What is being read of the run on show's recording, off the window's path (the state's `reading`, app.reads): the
  // read for `what` ('analysis', 'spectrum', 'axis', 'zoom', 'overlay'), or null. Only the run on show's: a read left
  // running for a run since let go is never said of this one
  QA.readingOf = (page, what, run) => {
    const st = QA.S.server || {}, cur = run || ((st.current || {})[page]);
    if (!cur) return null;
    return (st.reading || []).find((x) => x.page === page && x.for === what && x.run === cur) || null;
  };
  // The results on show for a page only where they are its run on show's (or a pass of a Repeat, or live): while
  // another run is read or could not be, null, and whatever draws from them draws nothing of the run before
  QA.resultsOn = (page) => {
    const r = QA.S.results[page], cur = ((QA.S.server || {}).current || {})[page];
    if (!r) return null;
    return r.runId && cur && r.runId !== cur ? null : r;
  };
  QA.arriving = (page) => {
    const st = QA.S.server, r = QA.S.results[page], cur = st && st.current ? st.current[page] : null;
    if (!cur || !r || !r.runId || r.runId === cur) return false;
    return !(QA.jobActive(st.job) && st.job.kind === 'repeat') && !(QA.S.live && QA.S.live.measurement === page);
  };
  QA.INFO = '<svg width="14" height="14" viewBox="0 0 24 24" class="ico" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 11v5.5"></path><path d="M12 7.7v.1"></path></svg>';
  // A group of choices, or a row of views, is one stop for the keyboard (its arrows move within it, main.js
  // QA.groupKey): the one the keyboard is on, else the choice made, else the first that can be had; the others out of
  // the Tab order. Every such group in the window, after each draw (QA.render), and as the keyboard moves within one.
  QA.ROVE = '[role="radiogroup"], [role="tablist"], [role="menu"]';
  QA.rove = (root, away) => {
    (root || document).querySelectorAll(QA.ROVE).forEach((g) => {
      const bs = Array.prototype.filter.call(g.querySelectorAll('button'), (b) => b.closest(QA.ROVE) === g && !b.disabled);
      if (!bs.length) return;
      const here = away ? -1 : bs.indexOf(document.activeElement);
      const on = bs.findIndex((b) => b.getAttribute('aria-checked') === 'true' || b.getAttribute('aria-selected') === 'true');
      const stop = here >= 0 ? here : on >= 0 ? on : 0;
      bs.forEach((b, i) => { const want = i === stop ? '0' : '-1'; if (b.getAttribute('tabindex') !== want) b.setAttribute('tabindex', want); });
    });
  };
  // A channel's chip as the page writes it ("L", "R"), said by the channels' names the settings give them (Left, Right,
  // Both): the letters seen, the names heard; what the chip holds
  QA.CH_SAID = { L: 'Left', R: 'Right', LR: 'Both', 'L×R': 'Both inputs, cross-correlated', 'L→R': 'Left driven, heard on the right', 'R→L': 'Right driven, heard on the left',
    'R−L': 'Right minus left', 'L−R': 'Left minus right', 'L over R': 'Left over right' };
  // a channel's mark as the window shows it: a reading of the two channels together is "Both" (it was "LR")
  QA.chShown = (ch) => (ch === 'LR' ? 'Both' : ch);
  // (as: the words heard in their place, where the page's column is of something else than the channel: "Left over right")
  QA.chSaid = (ch, as) => { const said = as || QA.CH_SAID[ch], shown = QA.chShown(ch); return !said || said === shown ? QA.esc(shown) : `<span aria-hidden="true">${QA.esc(shown)}</span><span class="sr">${QA.esc(said)}</span>`; };
  // A line a screen reader reads as a thing's description (aria-describedby): kept once, in a hidden list of its own
  // (index.html #saidTips), by an id made of its words; the words are the hover line's, never other words
  QA.tipId = (text) => {
    const t = String(text === null || text === undefined ? '' : text);
    let h = 0;
    for (let i = 0; i < t.length; i++) h = (h * 31 + t.charCodeAt(i)) | 0;
    let id = 'said-' + (h >>> 0).toString(36);
    if (typeof document !== 'undefined' && document.getElementById && document.createElement) {
      const box = document.getElementById('saidTips');
      if (box && box.appendChild && box.id === 'saidTips') {
        let el = document.getElementById(id);
        if (el && el.textContent !== t) { id += '-' + t.length; el = document.getElementById(id); }
        if (!el) { el = document.createElement('span'); el.id = id; el.textContent = t; box.appendChild(el); }
      }
    }
    return id;
  };
  QA.badge = (n, pos) => (QA.S && QA.S.ui.explain ? `<span class="badge" style="${pos}">${n}</span>` : '');
  // an (i): pressed, or pointed at for a moment, it opens a popover beside itself (help.js, QA.pressInfo) with the name of the
  // thing, its explanation, a line for each choice or the topic's first paragraph, and More, the topic in the Guide.
  // of: {name: the thing's name as it is drawn, key: the setting "group.key", card: a card's own (i)}
  // what a screen reader hears of it, from a name: its plain words, its first word lower-cased where it is a word ("About
  // level"), never a name's own capitals or a unit's ("About THD+N", "About ENOB (…), at the maximum input level")
  QA.about = (label) => 'About ' + QA.lowerFirst(QA.present && QA.present.plain ? QA.present.plain(String(label)) : String(label));
  QA.infoBtn = (topic, label, of) => `<button type="button" class="info" data-topic="${QA.esc(topic)}"${of && of.key ? ` data-for="${QA.esc(of.key)}"` : ''}${of && of.name ? ` data-name="${QA.esc(of.name)}"` : ''}${of && of.card ? ' data-card="1"' : ''} aria-label="${QA.esc(label || 'More about this')}" aria-haspopup="dialog" aria-expanded="false" aria-controls="infoPop">${QA.INFO}</button>`;

  // The (i)s of the hookup sheet, which stays as it was: its hover line, and its topic opened in the sheet itself
  QA.topicHover = (topic) => {
    const T = ((QA.S.help || {}).topics || {})[topic];
    if (!T) return '';
    if (T.hover) return T.hover;
    const first = String((T.paras || [])[0] || '').split(/(?<=[.!?])\s/)[0];
    return first && first.split(/\s+/).length <= 12 ? first : '';
  };
  QA.sheetInfo = (topic, label) => `<button type="button" class="info" data-topic="${QA.esc(topic)}" ${label && !/^About /.test(label) ? 'data-tip' : 'title'}="${QA.esc(label || 'More about this')}" aria-label="${QA.esc(label || 'More about this')}" aria-expanded="${!!(QA.S && QA.S.ui && QA.S.ui.topic === topic)}">${QA.INFO}</button>`;

  // -- the store ------------------------------------------------------------------------------------------------------------
  // panels renamed since a fold was kept: their earlier keys, read as the new ones (the interface's fold, saved folds)
  // (and, from the list of names, every panel renamed since: its former titles (`was`) read as its name today, on the page
  // the entry names where one former title became several panels, "Readings")
  const FOLD_ALIAS = { 'imp:The jig': 'imp:Impedance jig', 'creator:imp:The jig': 'creator:imp:Impedance jig' };
  QA.foldAlias = (k) => {
    if (FOLD_ALIAS[k]) return FOLD_ALIAS[k];
    const m = /^((?:creator:)?([a-z]+)):(.+)$/.exec(String(k)), T = QA.terms || {};
    if (!m || !T.panelWas || (T.panelNow || {})[m[3]]) return k;
    const hits = T.panelWas[m[3]] || [], e = hits.length === 1 ? hits[0] : hits.find((h) => (h.pages || []).indexOf(m[2]) >= 0);
    return e ? m[1] + ':' + e.name : k;
  };
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('qa403-ui') || '{}'); } catch (e) { saved = {}; }
  QA.S = {
    server: null, schema: null, help: { topics: {}, guides: {}, explain: [] },
    results: {}, resultsKey: {}, compare: {}, readings: {}, live: null, liveSeq: 0, overlayData: {}, sessions: null,
    ui: { arr: ['A', 'B', 'C', 'D'].indexOf(saved.arr) >= 0 ? saved.arr : 'A', theme: saved.theme || 'dark', dates: saved.dates || 'Auto', folded: Object.keys(saved.folded || {}).reduce((o, k) => { o[QA.foldAlias(k)] = saved.folded[k]; return o; }, {}), tilesOff: saved.tilesOff || {}, cardsOff: saved.cardsOff || {}, guide: !!saved.guide, why: saved.why !== false, plotH: +saved.plotH || 380, plotMine: !!saved.plotMine || (+saved.plotH > 0 && +saved.plotH !== 380), plotFill: !!saved.plotFill, explain: false, topic: null, fieldErr: {}, mono: !!saved.mono, navFind: '', showL: true, showR: true,
          cur: null, drag: null, mk: null, sheet: null, toast: null, connecting: false },
  };
  // Text folded away behind a control a person opens (a recipe's details, a long hint's explanation, a log entry's
  // whole words): a <details> whose state is kept by its key (QA.S.ui.opened), so a redraw never closes it. `summary`
  // and `body` are HTML.
  QA.foldKey = (key) => (((QA.S.server || {}).project || {}).path || '') + '|' + key;      // never the same fold in another project
  // (the same kept state for a <details> drawn by hand, a menu among them: its attributes, open where it was left open)
  QA.foldAttrs = (key) => ` data-fold="${QA.esc(QA.foldKey(key))}"${(QA.S.ui.opened || {})[QA.foldKey(key)] ? ' open' : ''}`;
  QA.fold = (key, summary, body, cls) => `<details class="fold${cls ? ' ' + cls : ''}" data-fold="${QA.esc(QA.foldKey(key))}"${(QA.S.ui.opened || {})[QA.foldKey(key)] ? ' open' : ''}><summary>${summary}</summary>${body}</details>`;
  // A long run of explanation as one line to act on and the rest folded: its first sentence, then "More" (a hint, a
  // log entry). Short text, or text with no sentence to stop at, is given whole.
  QA.firstSentence = (t, least) => { const s = String(t || ''); const m = new RegExp('^(.{' + (least || 12) + ',}?[.!?])\\s+(?=[A-Z“"(‘0-9−+])').exec(s); return m ? [m[1], s.slice(m[0].length)] : [s, '']; };
  QA.oneLine = (key, text, longer) => {
    // (each figure kept with its unit on a line)
    const t = String(text || ''), e = (x) => QA.keepUnits(QA.esc(x)); if (t.length <= (longer || 140)) return e(t);
    const [one, rest] = QA.firstSentence(t); if (!rest) return e(t);
    return e(one) + ' ' + QA.fold(key, 'More', '<span class="fold-rest">' + e(rest) + '</span>', 'inline');
  };
  QA.saveUi = () => { try { localStorage.setItem('qa403-ui', JSON.stringify({ arr: QA.S.ui.arr, mono: QA.S.ui.mono, theme: QA.S.ui.theme, dates: QA.S.ui.dates, folded: QA.S.ui.folded, tilesOff: QA.S.ui.tilesOff, cardsOff: QA.S.ui.cardsOff, guide: QA.S.ui.guide, why: QA.S.ui.why !== false, plotH: QA.S.ui.plotH, plotMine: !!QA.S.ui.plotMine, plotFill: QA.S.ui.plotFill })); } catch (e) { /* private mode */ } };
  // The appearance in force: dark or light; Auto follows the system's.
  const sysDark = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  QA.theme = () => (QA.S.ui.theme === 'auto' ? (sysDark && !sysDark.matches ? 'light' : 'dark') : QA.S.ui.theme === 'light' ? 'light' : 'dark');
  if (sysDark && sysDark.addEventListener) sysDark.addEventListener('change', () => { if (QA.S.ui.theme === 'auto' && QA.render) { if (QA.graph) QA.graph.invalidate(); QA.render(); } });
  // A date as the window shows it: the system's own way (Auto), or the form chosen under Appearance.
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  // Today's date as the app's times start (YYYY-MM-DD, the Mac's own time)
  QA.today = () => { const d = new Date(), z = (n) => (n < 10 ? '0' : '') + n; return d.getFullYear() + '-' + z(d.getMonth() + 1) + '-' + z(d.getDate()); };
  QA.fmtDay = (iso, year) => {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d)) return String(iso).slice(0, 10);
    const f = QA.S.ui.dates;
    if (f === 'ISO') return String(iso).slice(0, 10);
    if (f === 'Day first') return d.getDate() + ' ' + MONTHS[d.getMonth()] + (year ? ' ' + d.getFullYear() : '');
    if (f === 'Month first') return MONTHS[d.getMonth()] + ' ' + d.getDate() + (year ? ', ' + d.getFullYear() : '');
    return d.toLocaleDateString(undefined, year ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short' });
  };
  // a day the server wrote into its words ("12 Dec 2026") in the window's own date style: the API's words stay as they
  // are for programs, the window shows each day as the Dates setting has it (the owner, 16 December 2026)
  QA.reDay = (words) => String(words === null || words === undefined ? '' : words).replace(/\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4})\b/g,
    (x, d, mon, y) => QA.fmtDay(`${y}-${String(MONTHS.indexOf(mon) + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}T12:00:00`, true));
  // The graph's height: as dragged, or, filling, what the window leaves under the header and the graph's own head.
  // a window 1240 to 1439 wide (a laptop's 1280): where the graph's head and the cards' buttons are laid out for it
  QA.band1280 = () => !!(window.matchMedia && window.matchMedia('(min-width: 1240px) and (max-width: 1439px)').matches);
  // With the graph first, where the person chose no height, the graph is not filling the window and it has one pane,
  // the plot is as high as the room from its top to the first screen's foot, less the line under it, between 300 and
  // the stored height: reckoned in the draw that shows it (graph.render asks again once the graph's head is laid out),
  // so what stands above the graph (a notice, the Guide, the window's size) gives the right height in that one draw.
  // From the start of a measurement of the page until it ends the height is the one it had at the start.
  QA.plotFitted = (page) => {
    const ui = QA.S.ui, S = QA.settings() || {}, g = S[page] || {};
    if (ui.arr !== 'D' || ui.plotMine || ui.plotFill || !QA.graphFirst || !QA.graphFirst(page)) return null;
    if (g.panes && g.panes !== 'None' && g.panes !== g.view) return null;          // (a second pane: the stored height)
    const m = document.getElementById('main'), pb = document.getElementById('plotBox'), gr = document.getElementById('graph');
    if (!m || !pb || !gr || !pb.offsetHeight) return null;
    const stored = Math.max(200, Math.min(1600, Math.round(ui.plotH || 380)));
    const M = m.getBoundingClientRect(), P = pb.getBoundingClientRect(), G = gr.getBoundingClientRect();
    const top = P.top - M.top + m.scrollTop, under = Math.max(0, G.bottom - P.bottom);
    return Math.max(300, Math.min(stored, Math.floor(m.clientHeight - top - under)));
  };
  QA.plotHeight = () => {
    if (!QA.S.ui.plotFill) {
      const h = Math.max(200, Math.min(1600, Math.round(QA.S.ui.plotH || 380))), page = QA.page ? QA.page() : null;
      const live = !!page && QA.cardsLive && QA.cardsLive(page), held = QA.S.plotHeld;
      if (held && (!live || held.page !== page)) QA.S.plotHeld = null;
      if (live && QA.S.plotHeld) return QA.S.plotHeld.h;                            // (as it was when the measurement began)
      // (the height last drawn before the measurement began is the one it keeps: what the start changes above the graph
      // never moves it)
      const last = QA.S.plotLast;
      if (live) { QA.S.plotHeld = { page, h: last && last.page === page && last.arr === QA.S.ui.arr ? last.h : (QA.plotFitted(page) || h) }; return QA.S.plotHeld.h; }
      const fit = page ? QA.plotFitted(page) : null, out = fit === null ? h : fit;
      QA.S.plotLast = { page, arr: QA.S.ui.arr, h: out };
      return out;
    }
    const main = document.getElementById('main'), head = document.getElementById('graphHead'), cap = document.getElementById('plotCaption');
    // (room left for the traces' line under the plot where it stands there: 1240 to 1439 wide)
    const under = cap && cap.classList && !cap.classList.contains('hidden') ? cap.offsetHeight + 4 : 0;
    return Math.max(260, (main ? main.clientHeight : 800) - (head ? head.offsetHeight : 60) - 64 - under);
  };
  QA.settings = () => (QA.S.server ? QA.S.server.settings : null);
  // The project's ceiling, dBV at the device: 0 unless raised on the Project page (never on the jig). Typed generator levels
  // stay at or under 0 whatever it says; only a level reached from a measured gain goes above.
  QA.ceiling = () => { const s = (QA.settings() || {}).session || {}; return s.dut === 'jig' ? 0 : Math.max(0, Math.min(17.5, +s.ceiling || 0)); };
  QA.ceilingText = () => (QA.ceiling() > 0 ? '+' + QA.ceiling() : '0') + ' dBV';
  QA.over0 = () => (QA.ceiling() > 0 ? 'Above 0 dBV: a level typed here stays at 1 V RMS. Set the level at the device’s output to go higher, as far as this project’s ' + QA.ceilingText() + ' ceiling.' : 'Above the 0 dBV ceiling at the device: the app won’t play it.');
  QA.page = () => (QA.S.server ? QA.S.server.view.page : 'thd');
  // (0.54.0) the place on show with no project open: 'projects' (the Projects page) or 'analyzer' (the Analyzer page,
  // less what a project saves); null with a project open
  QA.place = () => (!QA.S.server || QA.S.server.project ? null : QA.page() === 'analyzer' ? 'analyzer' : 'projects');
  // (0.54.0) what closing a project does to it, said one way wherever a control closes one (Controller._switch): what
  // stays saved, what goes with the close, and what is lost if it was not saved
  QA.CLOSE = { stays: 'Its settings and saved runs are not affected.', clears: 'Its hookup confirmation, Undo and Redo history and graph overlays are cleared.',
    lost: 'Any unsaved continuous reading is lost.' };
  QA.closeWords = (lead) => [lead, QA.CLOSE.stays, QA.CLOSE.clears, QA.CLOSE.lost].join(' ');
  // what the two ways to the Projects page with a project open say, and why they are off (the program's own refusal)
  QA.closeTip = (lead) => ((QA.S.server || {}).closeRefused ? QA.S.server.closeRefused.say : QA.closeWords(lead));
  QA.isMeas = (p) => QA.MEAS.indexOf(p) >= 0;
  // a tone moved onto a bin of an n-frame block, and off a bin that repeats within 256 frames, as the analyzer's tones are
  // (qa403/signals.py bin_centred): 3000 Hz at 48 kHz on a 16k block plays 2997.07 Hz
  // How long the signal generator plays (app/gen.py acquire, qa403/live.py): whole FFT blocks until Play for has been
  // read and at least Averages of them, after the lead-in (2048 frames at 48 kHz, scaled with the rate, and the
  // analyzer's wait after a range change), with the output queued ahead of the inputs (the driver keeps 0.2 s of it, 5
  // chunks of 2048 frames at least) and the 10 ms fade out after the last block
  QA.genPlays = (G, rate) => {
    rate = rate || QA.rate();
    const st = QA.S.server && QA.S.server.analyzer, set = QA.settings().analyzer.settle;
    const settle = st && isFinite(st.settleS) ? +st.settleS : isFinite(+set) ? +set : 1.5;    // 'Measured', not yet measured: 1.5 s
    const blockS = G.fft / rate, blocks = Math.max(+G.avg || 1, Math.ceil(G.duration / blockS - 1e-9), 1);
    const lead = 2048 * Math.max(1, Math.floor(rate / 48000)), ahead = Math.max(5, Math.ceil(0.2 * rate / 2048)) * 2048;
    return { s: (lead + ahead) / rate + settle + 0.01 + blocks * blockS, blocks, blockS };
  };
  // A half goes to the even number, as Python's round in qa403/signals.py
  const evenRound = QA.evenRound = (x) => { const fl = Math.floor(x), fr = x - fl; return fr > 0.5 || (fr === 0.5 && fl % 2 !== 0) ? fl + 1 : fl; };
  QA.binCentred = (f, rate, n) => {
    const step = rate / n, gcd = (a, b) => (b ? gcd(b, a % b) : a), period = (kk) => n / gcd(n, kk);
    // (1054.6875 Hz at 48 kHz on 1024 points plays 1031.25 Hz, bin 22)
    let k = Math.max(1, evenRound(f / step));
    if (period(k) < Math.min(256, n)) {
      const near = [k - 1, k + 1].filter((kk) => kk >= 1);
      near.sort((a, b) => period(b) - period(a) || Math.abs(a * step - f) - Math.abs(b * step - f));
      k = near[0];
    }
    return k * step;
  };
  // What Signal generator plays of the settings G (qa403/signals.py loop_wave, app/gen.py build; tests/test_ui_rules_phase3_c.py holds
  // the two together): hz, the signal's own frequency, on a bin of the FFT block, or for a burst with a whole number of samples in
  // each cycle; silent: a square, triangle or sawtooth is its harmonics below 0.45 of the rate, and has none there; on, period: a
  // burst's cycles, cut to whole ones, onS and periodS their times; f2, the second tone, and f2Folded, whether it is one that
  // half the rate has folded back
  QA.genPlayed = (G, rate) => {
    const cycle = Math.max(4, evenRound(rate / G.freq)), hz = G.signal === 'Burst' ? rate / cycle : QA.binCentred(G.freq, rate, G.fft);
    const on = Math.trunc(G.on), period = Math.trunc(G.period), f2 = QA.binCentred(G.f2, rate, G.fft), heard = Math.abs(f2 - rate * Math.round(f2 / rate));
    return { hz, silent: ['Square', 'Triangle', 'Sawtooth'].indexOf(G.signal) >= 0 && hz >= 0.45 * rate, on, period, onS: on * cycle / rate, periodS: period * cycle / rate, f2: heard, f2Folded: f2 > rate / 2 };
  };
  QA.rate = () => { const s = QA.S.server; return (s && s.analyzer.rate) || (s && s.settings.analyzer.rate) || 48000; };
  QA.wiring = (path) => {
    const mixed = path.mode === 'Mixed';
    const out = (mixed ? path.out : path.mode).toLowerCase(), inn = (mixed ? path.in : path.mode).toLowerCase();
    return { out, in: inn, bal: out === 'balanced', balIn: inn === 'balanced', mixed, channels: { Left: 'L', Right: 'R', Both: 'LR' }[path.chan],
      outs: path.chan === 'Both' ? ['L', 'R'] : [path.chan === 'Right' ? 'R' : 'L'] };
  };
  // -- the level set at the device's output (the same rules as app/engine.py drive_of) -----------------------------------
  QA.PROBE = { below: 40, max: -20, min: -100, peakV: 40 };
  // The gain before the inputs (Signal path: a preamp positive, a divider or probe negative) of the input with the most:
  // a level at the device reaches the analyzer's inputs this much up. The peak a sine of `dbv` (dBV RMS at the device)
  // puts on the analyzer's inputs, after it: the same calculation as app/engine.py input_peak_v, which a run's refusal uses
  QA.extMaxDb = (settings) => { const p = (settings || QA.settings() || {}).path || {}; return Math.max(+p.extL || 0, +p.extR || 0); };
  QA.inputPeak = (dbv, settings) => Math.SQRT2 * Math.pow(10, (dbv + QA.extMaxDb(settings)) / 20);
  // Square & triangle response's overshoot allowance, a share of a square's step, twice its flat top (app/wave.py
  // OVERSHOOT_BUDGET; a triangle has none), and its rule: the flat top (a triangle's peak) on the inputs, with that
  // allowance, past the line (wave.past_the_line)
  QA.OVERSHOOT_BUDGET = 0.30;
  QA.wavePeakFactor = (shape) => (shape === 'Square' ? 1 + 2 * QA.OVERSHOOT_BUDGET : 1);
  QA.waveFlatPast = (flat, shape) => flat * QA.wavePeakFactor(shape) > QA.PROBE.peakV + 1e-9;
  QA.loadOhms = () => { const s = QA.settings(); return s && s.session.dut === 'device' ? (+s.session.load || 0) : 0; };
  // a bound rounded away from what it bounds, at dp decimals: up for "<" (less than), down for ">" (more than)
  QA.roundOut = (v, dp, up) => { const k = Math.pow(10, dp); return (up ? Math.ceil(v * k - 1e-9) : Math.floor(v * k + 1e-9)) / k; };
  // (0.52.0) what a product under the noise lies below, dB against the run's reference: its threshold where the run saved
  // one (Three-tone), else its noise times the gate it had to pass, 0.11 dB higher for the two figures' rounding (a pair's
  // product), else its noise (app.present_pages.product_bound is the same rule)
  QA.productBound = (p) => {
    if (!p) return null;
    const fin = (x) => typeof x === 'number' && isFinite(x);
    if (fin(p.boundDbc)) return p.boundDbc;
    if (!fin(p.floorDbc)) return null;
    const gate = fin(p.seenDb) ? Math.pow(10, p.seenDb / 10) - 1 : 0;
    return gate > 0 ? p.floorDbc + 10 * Math.log10(gate) + 0.11 : p.floorDbc;
  };
  // (0.52.0) a graded figure with enough decimals to show on which side of its limit it lies, where `dp` decimals hide
  // it (−79.96 against at most −80 at one decimal: "−79.96"); at `dp` otherwise (app.limits.side_text is the same rule)
  QA.sideFixed = (v, lims, dp) => {
    const ls = (lims || []).filter((x) => typeof x === 'number' && isFinite(x));
    for (let d = dp; d <= 6; d += 1) {
      const k = Math.pow(10, d), p = Math.round(v * k) / k;
      if (ls.every((l) => v === l || (p !== l && (p > l) === (v > l)))) return QA.minus(v.toFixed(d));
    }
    return QA.minus(v.toFixed(6));
  };
  QA.wParts = (w) => (!isFinite(w) || w === null ? ['—', 'W'] : w >= 100 ? [w.toFixed(1), 'W'] : w >= 1 ? [w.toFixed(3), 'W'] : w >= 0.001 ? [(w * 1000).toPrecision(4), 'mW'] : [QA.plain(w * 1e6, 3), 'µW']);
  QA.vParts = (v) => (!isFinite(v) || v === null ? ['—', 'V'] : v >= 1 ? [v.toFixed(3), 'V'] : v >= 0.001 ? [(v * 1000).toPrecision(4), 'mV'] : [QA.plain(v * 1e6, 3), 'µV']);
  QA.outText = (x, d) => (d.unit === 'V' ? QA.vParts(x).join(' ') + ' RMS' : QA.wParts(x).join(' ') + ' into ' + d.R + ' Ω');
  QA.probeLevel = (targetDbv, below) => Math.max(QA.PROBE.min, Math.min(QA.PROBE.max, targetDbv - (below || QA.PROBE.below)));
  QA.drive = (meas, settings) => {
    const s = settings || QA.settings();
    const g = s && s[meas];
    if (!g || !g.drive || g.drive === 'Generator' || (meas === 'thd' && g.wave !== 'Sine') || meas === 'wave') return null;   // wave: its own Vpp
    const R = s.session.dut === 'device' ? (+s.session.load || 0) : 0, V = g.drive === 'Output volts', unit = V ? 'V' : 'W';
    const sw = QA.swept(meas, g);
    const own = meas === 'tvl' && g.plan === 'Custom' ? (QA.parseList(g.list) || []).filter((x) => x > 0).sort((a, b) => a - b) : null;
    const lo = own ? own[0] : sw ? g['from' + unit] : g['out' + unit], hi = own ? own[own.length - 1] : sw ? g['to' + unit] : g['out' + unit];
    const d = { by: g.drive, unit, R, lo, hi, err: null, fromDbv: NaN, targetDbv: NaN };
    if (!V && !(R > 0)) { d.err = 'Watts need the load: name the device and its load on the Project page.'; return d; }
    const dbv = (x) => (V ? 20 * Math.log10(x) : 10 * Math.log10(x * R));
    d.fromDbv = dbv(lo); d.targetDbv = dbv(hi); d.text = QA.outText(hi, d);
    const peak = QA.inputPeak(d.targetDbv, s);           // at the analyzer's inputs, after whatever sits before them
    d.peakV = peak;
    if (peak > QA.PROBE.peakV + 1e-9) d.err = d.text + ' is ' + peak.toFixed(1) + ' V peak at the analyzer’s inputs, above the ' + QA.PROBE.peakV + ' V the app drives to.';
    return d;
  };
  // How a setting has changed since the run on show: 'run' (amber), 'applied' (blue) or null.
  QA.changeOf = (group, key, meas) => {
    const s = QA.S.server;
    if (!s || !meas || !s.changes[meas]) return null;
    const hit = (list) => list.some((c) => c.group === group && c.key === key);
    return hit(s.changes[meas].run) ? 'run' : hit(s.changes[meas].applied) ? 'applied' : null;
  };
  // The settings changed since a measurement's run on show, each once: {id: 'group.key', kind: 'run' | 'applied', group,
  // key, label, was (the run on show's value), recipe (a recipe's step set it: its words)}, those for the next run first
  QA.changedItems = (meas) => {
    const s = QA.S.server, ch = s && meas && s.changes ? s.changes[meas] : null;
    if (!ch) return [];
    const out = [], seen = {};
    [['run', ch.run || []], ['applied', ch.applied || []]].forEach((p) => p[1].forEach((c) => {
      const id = c.group + '.' + c.key;
      if (!seen[id]) { seen[id] = 1; out.push(Object.assign({}, c, { id, kind: p[0] })); }
    }));
    return out;
  };
  // A setting's value that stands for none: in the words its control or its page says it in ("0: not stated")
  // The fields of the person's that 0 stands empty for ("not entered"): their box is drawn empty with "not entered" in
  // it, and an empty box is sent as 0 (the stored value stays 0)
  QA.ZERO_EMPTY = ['dac.warmupMin', 'dac.temperatureC', 'dac.mainsV', 'dac.fullScaleV', 'dac.inputBits', 'session.loadWatts', 'path.extMaxV'];
  QA.SENTINELS = { 'session.load': { 0: 'none named' }, 'dac.inputBits': { 0: 'not entered' }, 'zout.load2': { 0: 'no load' } };
  QA.sentinelWords = (g, k, v) => { const t = QA.SENTINELS[g + '.' + k]; return t && v !== null && v !== undefined && Object.prototype.hasOwnProperty.call(t, +v) && isFinite(+v) ? t[+v] : null; };
  // A choice's name as its control writes it: cut at its first ": ", " · " or " (" when long ("Auto: the smallest that
  // fits", "32k · 683 ms · 1.5 Hz bins"), " (recommended)" left off, the setting's unit after a bare number ("+6" → "+6
  // dBV"), "points" after an FFT size ("32k", "1M")
  QA.choiceAsWritten = (g, k, label) => {
    let w = String(label).replace(/ \(recommended\)$/, '');
    // (a long label cut at its first qualifier; never inside a list, "Rate, level and continuity" is its own name)
    if (w.length > 22) { const at = [': ', ' · ', ' ('].concat(/^[^,(:·]+(?:, [^,(:·]+)* and [^,(:·]+$/.test(w) ? [] : [', ']).map((c) => w.indexOf(c)).filter((i) => i > 0); if (at.length) w = w.slice(0, Math.min.apply(null, at)); }
    else if (w.indexOf(' · ') > 0 && /^\d+(?:\.\d+)?[kM] · /.test(w)) w = w.slice(0, w.indexOf(' · '));
    const u = ((((QA.S.schema || {}).groups || {})[g] || {})[k] || {}).unit || '';
    return /^[−+-]?\d[\d.,]*$/.test(w) && u ? w.replace(/^-/, '−') + ' ' + u : /^\d+(?:\.\d+)?[kM]$/.test(w) ? w + ' points' : w;
  };
  // A value as a control in `html` (a page's panels) writes it: a choice's name, or a field's figure with its unit;
  // null where no control of group.key is there
  QA.controlWords = (html, g, k, v) => {
    const id = QA.esc(g + '.' + k), val = QA.esc(String(v));
    const sel = new RegExp('<select data-set="' + id.replace('.', '\\.') + '"[^>]*>([\\s\\S]*?)</select>').exec(html);
    if (sel) {
      const o = new RegExp('<option value="' + val.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '"[^>]*>([^<]*)</option>').exec(sel[1]);
      return o ? QA.choiceAsWritten(g, k, QA.unesc(o[1])) : null;
    }
    const seg = new RegExp('data-set="' + id.replace('.', '\\.') + '" data-v="' + val.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '"[^>]*>([^<]*)</button>').exec(html);
    if (seg) return QA.choiceAsWritten(g, k, QA.unesc(seg[1]));
    const inp = new RegExp('<input data-set="' + id.replace('.', '\\.') + '"([^>]*)>').exec(html);
    if (inp) {
      const u = /data-unit="([^"]*)"/.exec(inp[1]), shown = /value="([^"]*)"/.exec(inp[1]), add = /data-add="([^"]*)"/.exec(inp[1]);
      if (!shown || shown[1] === '') return null;
      return QA.unesc(shown[1]).replace(/(^|, ?)-(?=[\d.])/g, '$1−') + (u ? ' ' + (add ? 'dBrG' : QA.unesc(u[1])) : '');
    }
    return null;
  };
  QA.unesc = (t) => String(t).replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
  // The unit of a setting whose unit hangs on another (a level sweep's own list, in the unit its levels are set in; a
  // rating in its unit) or that its control writes though the setting has none (a list of frequencies), under settings `s`
  QA.UNIT_OF = { 'fr.marks': () => 'Hz', 'tvf.list': () => 'Hz',
    'tvl.list': (s) => ((s.tvl || {}).drive === 'Output volts' ? 'V' : (s.tvl || {}).drive === 'Output watts' ? 'W' : 'dBV'),
    'session.rated': (s) => ((s.session || {}).ratedUnit === 'V' || (s.session || {}).ratedUnit === 'mW' ? s.session.ratedUnit : 'W') };
  QA.unitOf = (g, k, s) => { const f = QA.UNIT_OF[g + '.' + k]; return f && s ? f(s) : null; };
  // A file by its name, never its path; beside another of the same name, from the folder on in which the two differ
  QA.fileWords = (v, other) => {
    const a = String(v).split('/'), b = String(other || '').split('/'), end = (x, n) => x.slice(-n).join('/');
    let n = 1;
    while (other && other !== v && n < a.length && end(a, n) === end(b, n)) n += 1;
    return '“' + end(a, n) + '”';
  };
  // A setting's value in words where no control of this page writes it: the choice as named, a number with its unit
  // (a sample rate in kHz), a text in quotes, On or Off
  QA.valueWords = (group, key, v, s) => {
    const f = (((QA.S.schema || {}).groups || {})[group] || {})[key] || {}, u = QA.unitOf(group, key, s || QA.settings()) || f.unit || '';
    if (v === null || v === undefined) return 'none';
    if (typeof v === 'boolean') return v ? 'On' : 'Off';
    if (group === 'dac' && key === 'device' && v === '') return 'none chosen';      // (a device never chosen)
    if (group === 'gen' && key === 'file' && v !== '') return QA.fileWords(v);
    if (f.type === 'text') return v === '' ? (QA.UNIT_OF[group + '.' + key] ? 'none' : 'empty') : QA.UNIT_OF[group + '.' + key] ? v + ' ' + u : '“' + v + '”';
    const sent = QA.sentinelWords(group, key, v);
    if (sent) return sent;
    if (typeof v === 'number') return u === 'Hz' ? QA.hzShort(v) : u === 'Ω' ? QA.ohms(v) : String(v).replace(/^-/, '−') + (u ? ' ' + u : '');
    // a choice's name (a stored code said as the window says it: QA.choiceWord), a list in its unit
    if (f.type === 'enum') return QA.choiceWord(QA.termChoice(group, key, v));
    return String(v) + (u && /\d$/.test(String(v)) ? ' ' + u : '');
  };

  // -- time left, counted down by the window ---------------------------------------------------------------------------------
  // The app's state gives some times as seconds left when it was built (the clock settling after a rate change); nothing
  // new comes while they run out, so the window counts them down itself from when the state arrived, redrawing once a
  // second while one is on show, and asks for the state again as one reaches zero so it goes when the app says it has.
  QA.nowMs = () => Date.now();
  QA.stateAt = null;                       // when the state on show arrived (main.js onState)
  QA.onCountdownEnd = null;                // main.js: ask for the state again
  let tickT = null;
  // Seconds of `secs` (as given in the state) still to go now; 0 once it has run out
  QA.left = (secs) => {
    if (!(secs > 0)) return 0;
    if (QA.stateAt === null) QA.stateAt = QA.nowMs();
    const left = Math.max(0, secs - (QA.nowMs() - QA.stateAt) / 1000);
    if (left > 0 && tickT === null) {
      const ms = Math.ceil(((left % 1) || 1) * 1000) + 20;             // just past the next whole second shown
      tickT = setTimeout(() => QA.countdownTick(left * 1000 <= ms), ms);
    }
    return left;
  };
  // The whole seconds a countdown shows (what Math.ceil of the time left reads)
  QA.leftSecs = (secs) => Math.ceil(QA.left(secs));
  QA.countdownTick = (ended) => {
    tickT = null;
    QA.render();                           // a draw only rewrites what changed: the figure; a field being typed in is left alone
    if (ended && QA.onCountdownEnd) QA.onCountdownEnd();
  };

  // -- render scheduling and actions ------------------------------------------------------------------------------------------
  let pending = false, due = null;
  QA.renderers = [];
  // On the next frame, or after renderWait ms when frames don't come (a hidden or occluded window gets none). The hidden
  // self-test window, which nobody looks at, sets it shorter (selftest.js).
  QA.renderWait = 80;
  QA.render = () => {
    if (pending) return;
    pending = true;
    let raf = 0, tm = 0;
    const run = () => {
      if (!pending) return;
      pending = false;
      due = null;
      cancelAnimationFrame(raf);
      clearTimeout(tm);
      for (const fn of QA.renderers) {
        try { fn(); } catch (e) { console.error(e); QA.report('render', e); }
      }
      QA.rove();
      const later = QA.S.focusLater;
      if (later) { QA.S.focusLater = null; if (!document.activeElement || document.activeElement === document.body) QA.focusAgain(later); }
      // the control a person used, found again in what was just drawn: the keyboard stays where it was
      const f = QA.S.ui.focusNext;
      if (f) { QA.S.ui.focusNext = null; const el = document.querySelector(f); if (el) el.focus(); }
    };
    due = run;
    raf = requestAnimationFrame(run);
    tm = setTimeout(run, QA.renderWait);
  };
  // A draw asked for and not yet done, done now (the self-test looks at the window only once it shows what it was told):
  // true if there was one
  QA.renderNow = () => { if (!pending || !due) return false; due(); return true; };
  QA.actions = {};
  QA.on = (name, fn) => { QA.actions[name] = fn; };
  QA.errors = [];
  // The label a page's view setting holds (as annotations are kept): "" for a page with one view
  QA.viewLabel = (page) => {
    const g = QA.settings()[page] || {};
    // Intermodulation's spectrum keeps '' (notes made before have it); a multitone at one level has a second view
    if (page === 'imd') return g.std === 'Multitone' && g.mode === 'Single' && g.view === 'Distortion against frequency' ? g.view : '';
    return page === 'xtalk' || page === 'cmrr' ? '' : String(g.view || g.show || '');
  };
  // the view a note is made on: on one tone of a DAC run, that view and tone ("Spectrum · −60 dBFS"), so a note on one
  // tone never shows on another
  // A note's place on a page's graph, as it is saved: its view's label; on a DAC run's page drawn from its presentation,
  // a short stable id (plots.note_place, the same rule): the view and the tone ("spectrum:t60", "density:t1"), the
  // spectrum one place whether drawn from the raw capture or from what the run kept
  QA.noteView = (page) => {
    const P = QA.present && QA.present.dac(page) ? QA.present : null;
    if (!P) return QA.viewLabel(page);
    const v = P.view(page), s = P.stim(page), fam = !v || v === 'kept' || v.indexOf('spectrum') === 0 ? 'spectrum' : v;
    return fam + (s && (fam === 'spectrum' || fam === 'density') ? ':' + s.id : '');
  };
  // whether a note shows where the page's graph now is: at its own place; on a DAC run's page drawn tone by tone, also a
  // note an earlier version kept under one of the page's view labels (Spectrum, Bands, …), on every tone of the view that
  // label drew (its own where the run has it, else the run's first, the spectrum), as plots.note_places has it
  QA.noteHere = (page, a) => {
    const id = QA.noteView(page);
    if (a.view === id) return true;
    if (!(QA.present && QA.present.dac(page)) || String(a.view).indexOf(':') >= 0) return false;
    const map = (QA.CAPABLE_VIEW_MAP || {})[page] || {};
    if (!(a.view in map)) return false;
    const have = (QA.present.of(page).views || []).map((v) => v.id);
    const drew = have.indexOf(map[a.view]) >= 0 ? map[a.view] : 'spectrum';
    return (drew.indexOf('spectrum') === 0 ? 'spectrum' : drew) === id.split(':')[0];
  };
  QA.report = (where, e) => { QA.errors.push(where + ': ' + (e && e.message ? e.message : e && e.code ? e.code + ' ' + e.message : e)); };
  window.addEventListener('error', (e) => QA.report('error', (e.message || 'script error') + ' at ' + (e.filename || '').split('/').pop() + ':' + e.lineno));
  window.addEventListener('unhandledrejection', (e) => QA.report('promise', e.reason));

  // A control told by what it is of, never by where it stands: its region (the part of the window drawn as one), its
  // tag, its action or setting, its run, figure, topic, row (data-n, data-i), the fold it heads, a table box's name; the
  // value of a choice (one of a group, a radio button, a tab: it is which choice it is); never a value that changes as
  // it is pressed (a toggle's data-v, a choice's data-patch). One with none of these is told by its hover line or its
  // words. QA.focusKey(el) -> {sel, nth, of, region}: the selector, which of the controls alike it is, of how many.
  // (every data- attribute names what a control is of, a new one too, but those that change as it is pressed or that the
  // window puts on it: a toggle's or a choice's value is held apart, a patch, the hover line, marks of drawing)
  const NOT_KEY = ['data-v', 'data-patch', 'data-tip', 'data-ax', 'data-ax-pos', 'data-tabbed', 'data-grid-role', 'data-x', 'data-q'];
  const keyAttrs = (el) => Array.prototype.filter.call(el.attributes, (a) => (a.name.indexOf('data-') === 0 && NOT_KEY.indexOf(a.name) < 0) || a.name === 'name' || a.name === 'id').map((a) => a.name);
  const isChoice = (el) => el.type === 'radio' || /^(radio|tab|menuitemradio)$/.test(el.getAttribute('role') || '') || !!(el.closest && el.closest(QA.ROVE));
  const regionOf = (el) => { for (let x = el.parentElement; x; x = x.parentElement) if (x.id && QA.REGIONS.indexOf(x.id) >= 0) return x; return null; };
  QA.REGIONS = ['bar', 'nav', 'titlebar', 'banners', 'panels', 'pageExtra', 'tilesHead', 'tiles', 'graphHead', 'plotOverlay', 'plotCaption', 'noteList', 'steps', 'compare',
    'moreLimits', 'film', 'foot', 'sheet', 'creator', 'welcome', 'guide', 'toast'];
  QA.focusKey = (el) => {
    if (!el || el === document.body || !el.tagName || !el.querySelectorAll) return null;
    let sel;
    if (el.tagName === 'SUMMARY' && el.parentElement && el.parentElement.dataset && el.parentElement.dataset.fold !== undefined) sel = 'details[data-fold="' + CSS.escape(el.parentElement.dataset.fold) + '"] > summary';
    else {
      const parts = keyAttrs(el).map((a) => '[' + a + '="' + CSS.escape(el.getAttribute(a)) + '"]');
      if (el.hasAttribute('data-v') && isChoice(el)) parts.push('[data-v="' + CSS.escape(el.getAttribute('data-v')) + '"]');
      if (!parts.length && el.hasAttribute('data-tip')) parts.push('[data-tip="' + CSS.escape(el.getAttribute('data-tip')) + '"]');
      const cls = typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/).map((c) => CSS.escape(c)).join('.') : '';
      sel = el.tagName.toLowerCase() + (parts.length ? parts.join('') : cls);
      if (!parts.length && !cls) return null;
    }
    const region = regionOf(el), alike = region ? Array.prototype.filter.call(region.querySelectorAll(sel), (x) => !x.disabled) : [el];
    // (one told by its words where nothing else tells it: the same words)
    const words = !/\[/.test(sel) && el.tagName !== 'SUMMARY' ? String(el.textContent || '').trim() : null;
    const same = words !== null ? alike.filter((x) => String(x.textContent || '').trim() === words) : alike;
    const near = el.closest('[data-panel], [data-fig], [data-recipe], .fcard, section[aria-label]');
    // (one of a choice's controls: by what the choice is of too, since its form changes with the number of its choices)
    const ck = el.closest('[data-ck]');
    return { sel, ck: ck ? ck.getAttribute('data-ck') : null, nth: Math.max(0, same.indexOf(el)), of: same.length, words, region: region ? region.id : null, row: el.getAttribute('data-n') !== null || el.getAttribute('data-i') !== null,
      near: near ? (near.hasAttribute('data-panel') ? '[data-panel="' + CSS.escape(near.getAttribute('data-panel')) + '"]' : near.hasAttribute('data-fig') ? '[data-fig="' + CSS.escape(near.getAttribute('data-fig')) + '"]'
        : near.hasAttribute('data-recipe') ? '[data-recipe="' + CSS.escape(near.getAttribute('data-recipe')) + '"]' : null) : null };
  };
  // The control a key names, put back with the keyboard on it: the one of that identity in its region (where several
  // are alike, the same of as many); where none or several unlike are left, a stated successor (QA.SUCCESSOR, Run for
  // Stop; a row gone, the same control of the row now in its place, else the head of what held it); never another
  // control of the region, never nothing said. True when the keyboard is there.
  // (0.52.0) the analyzer's input impedance as the impedance measurements take it off, in one set of words wherever it is said
  QA.rinWords = (v) => (+v === 200000 ? '200 kΩ across IN+ and IN−' : '100 kΩ from IN+ to ground');
  QA.SUCCESSOR = { run: 'stop', stop: 'run', 'outputs-off': 'run', 'tiles-edit': 'tiles-edit', 'settings-undo': 'settings-redo' };
  const usable = (x) => !x.disabled && x.getClientRects().length && (x.tabIndex >= 0 || x.matches('summary'));
  const headOf = (from) => {
    const box = from && from.closest ? from.closest('section, aside, .card, .panel, [role="dialog"], [role="alertdialog"], header, nav, footer') || from : null;
    const h = box && box.querySelector ? box.querySelector('h1, h2, h3, h4') : null;
    return [h, box].some((to) => {
      if (!to || !to.focus) return false;
      if (to.tabIndex < 0 && !to.hasAttribute('tabindex')) to.setAttribute('tabindex', '-1');
      to.focus({ preventScroll: true });
      return document.activeElement === to;
    });
  };
  // (a choice drawn in its other form, or without the entry the keyboard was on: its pulldown, or the choice made of its buttons)
  const choiceStop = (R, ck) => {
    const box = Array.prototype.find.call(R.querySelectorAll('[data-ck]'), (x) => x.getAttribute('data-ck') === ck);
    if (!box) return null;
    return box.tagName === 'SELECT' ? box : box.querySelector('button[aria-checked="true"]:not(:disabled)') || box.querySelector('button:not(:disabled)');
  };
  QA.focusAgain = (key, root) => {
    if (!key || !document.querySelectorAll) return false;
    if (typeof key === 'string') key = { sel: key, nth: 0, of: 1, words: null, region: null };
    const R = (key.region && document.getElementById(key.region)) || root || document;
    let all = Array.prototype.filter.call(R.querySelectorAll(key.sel), (x) => !x.disabled);
    if (key.words !== null && key.words !== undefined) all = all.filter((x) => String(x.textContent || '').trim() === key.words);
    let el = all.length === key.of ? all[key.nth] : all.length === 1 && !key.row ? all[0] : null;
    if (!el) {
      const act = /\[data-act="([^"]+)"\]/.exec(key.sel), next = act && QA.SUCCESSOR[act[1]];
      if (next) el = Array.prototype.find.call(R.querySelectorAll('[data-act="' + next + '"]'), usable) || null;
    }
    if (!el && key.ck) el = choiceStop(R, key.ck);
    if (el && usable(el)) { el.focus({ preventScroll: true }); if (document.activeElement === el) return true; }
    // (none of it, or nothing to put the keyboard on: the head of what held it, said by its words)
    const near = key.near && R.querySelector ? R.querySelector(key.near) : null;
    if (near && headOf(near.querySelector('.panel-fold, h2, h3, h4') || near)) return true;
    return key.region ? headOf(document.getElementById(key.region)) : false;
  };
  // Replace a region's HTML only when it changed, and never while the user is typing in it.
  const last = {};
  // While a field is being typed into, its region isn't redrawn, but the hints in it follow what the app now says (a value
  // accepted in the field before changes the hints beside the others): each hint put right in place, when the region
  // still has the same hints as it is drawn now. The field itself, and everything else, waits for the redraw after it.
  const followHints = (el, html, active) => {
    if (!el.querySelectorAll || !document.createElement) return;
    const now = el.querySelectorAll('.hint');
    if (!now.length) return;
    const box = document.createElement('div');
    box.innerHTML = html;
    const next = box.querySelectorAll('.hint');
    // (a hint with an id, its field's, follows by its id; the others by their place, where the region has as many)
    const byId = {};
    Array.prototype.forEach.call(next, (h) => { if (h.id) byId[h.id] = h; });
    for (let i = 0; i < now.length; i++) {
      if (now[i].contains(active)) continue;
      const n = now[i].id ? byId[now[i].id] : next.length === now.length ? next[i] : null;
      if (!n) continue;
      if (now[i].innerHTML !== n.innerHTML) now[i].innerHTML = n.innerHTML;
      if (now[i].className !== n.className) now[i].className = n.className;
    }
  };
  // The settings column while one of its fields is typed into: the card of what changed since this run, every row but
  // the one typed in, and the panels' heads follow what the app now says (each found by its setting or its fold), so the
  // count, the marks and each Undo are never of an earlier state
  const followChanges = (el, html, active) => {
    if (!el.querySelectorAll || !document.createElement || el.id !== 'panels') return;
    const box = document.createElement('div');
    box.innerHTML = html;
    if (!box.querySelector || !el.querySelector) return;
    const key = (r) => { const x = r.querySelector('[data-set]'); return x ? x.getAttribute('data-set') : null; };
    // (where the column's head goes: first, after the tour's badge where it is drawn)
    // (and after the head with Show descriptions)
    const head = () => { let x = el.firstElementChild; while (x && x.classList && (x.classList.contains('badge') || x.classList.contains('col-head'))) x = x.nextElementSibling; return x; };
    // the next run's path, first in the column, follows too (it holds no field): changed, added or removed
    const path = el.querySelector('.next-run'), pathNext = box.querySelector('.next-run');
    if (path && pathNext) { if (path.outerHTML !== pathNext.outerHTML) path.outerHTML = pathNext.outerHTML; }
    else if (path) path.remove();
    else if (pathNext) el.insertBefore(pathNext, head());
    const card = el.querySelector('.chg-box'), next = box.querySelector('.chg-box');
    if (card && !card.contains(active)) { if (next) card.outerHTML = next.outerHTML; else card.remove(); }
    else if (!card && next) {
      // (under the next run's path; else first)
      const lead = el.querySelector('.next-run');
      if (lead) lead.parentNode.insertBefore(next, lead.nextSibling);
      else el.insertBefore(next, head());
    }
    const fresh = {};
    box.querySelectorAll('.row').forEach((r) => { const k = key(r); if (k && !(k in fresh)) fresh[k] = r; });
    el.querySelectorAll('.row').forEach((r) => { const k = key(r); if (k && fresh[k] && !r.contains(active) && r.outerHTML !== fresh[k].outerHTML) r.outerHTML = fresh[k].outerHTML; });
    const heads = {};
    box.querySelectorAll('.panel-head').forEach((h) => { const b = h.querySelector('[data-key]'); if (b) heads[b.getAttribute('data-key')] = h; });
    el.querySelectorAll('.panel-head').forEach((h) => { const b = h.querySelector('[data-key]'), n = b && heads[b.getAttribute('data-key')]; if (n && !h.contains(active) && h.outerHTML !== n.outerHTML) h.outerHTML = n.outerHTML; });
  };
  // A region drawn again at the next render whatever its HTML (a reply that put the program's own values back under
  // boxes that still show what was typed: the limits editor's, 0.31.0)
  QA.forget = (id) => { last[id] = null; };
  // What a region left alone would hold if it were drawn now (a field of it typed into, or a pulldown's list open)
  const waits = {};
  QA.regionId = (el) => { const r = regionOf(el); return r ? r.id : null; };
  // Whether what a pulldown was set to is among its setting's choices as they are now: its region may have waited to be drawn
  // while its list was open, and the setting may have another list by then, segmented buttons, or no control at all
  QA.stillOffered = (sel) => {
    const html = waits[QA.regionId(sel)];
    if (!html) return true;
    const box = document.createElement('div');
    box.innerHTML = html;
    const now = Array.prototype.find.call(box.querySelectorAll('[data-ck]'), (x) => x.getAttribute('data-ck') === sel.dataset.ck);
    if (!now) return false;
    return Array.prototype.some.call(now.querySelectorAll('option, button[data-v]'), (o) => !o.disabled && (o.tagName === 'OPTION' ? o.value : o.dataset.v) === sel.value);
  };
  QA.setHTML = (el, html) => {
    if (!el) return;
    if (last[el.id] === html) return;
    if (waits[el.id]) waits[el.id] = null;
    const active = document.activeElement;
    // (being typed into: a field of words or figures, a select whose list is open, a word being composed; never a radio
    // button or a box ticked, whose change is drawn at once)
    // (a field of words with the keyboard on it but nothing typed in it yet, a dialog's first field among them, is drawn
    // again like any control, the keyboard and its selection put back: only what is typed is never written over)
    const words = !!active && ((active.tagName === 'INPUT' && active.type !== 'checkbox' && active.type !== 'radio') || active.tagName === 'TEXTAREA');
    const typing = !!active && el.contains(active) && ((words && (QA.S.typed === active || QA.composing || !QA.writesOverNothing(el, html)))
      || (active.tagName === 'SELECT' && QA.S.selectOpen === active));
    if (typing) {
      // being typed into: left alone, except a search box whose list must follow each key (data-live): redrawn, the cursor put back
      if (!(active.dataset && active.dataset.live !== undefined && active.id) || QA.composing || (QA.S.typed !== active && !QA.writesOverNothing(el, html, active))) {
        // (the region now differs from any HTML drawn whole: the next state is compared afresh, so a mark put back is repaired)
        followChanges(el, html, active); followHints(el, html, active); last[el.id] = null; waits[el.id] = html; return;
      }
      const id = active.id, a = active.selectionStart, b = active.selectionEnd, dir = active.selectionDirection, sl = active.scrollLeft, st = active.scrollTop;
      last[el.id] = html;
      el.innerHTML = html;
      const again = document.getElementById(id);
      if (again) { again.focus({ preventScroll: true }); try { again.setSelectionRange(a, b, dir || 'none'); } catch (e) { /* a field without a selection */ } again.scrollLeft = sl; again.scrollTop = st; }
      return;
    }
    // the control that had the keyboard keeps it across the redraw: found again by what it is of (QA.focusKey); one
    // that can take the keyboard only once the draw is done (a table box that scrolls) gets it then (QA.render)
    const fk = active && active !== el && el.contains(active) ? QA.focusKey(active) : null;
    const sel = fk && words && typeof active.selectionStart === 'number' ? [active.selectionStart, active.selectionEnd, active.selectionDirection] : null;
    last[el.id] = html;
    el.innerHTML = html;
    if (fk && !el.contains(document.activeElement) && !refocus(fk)) { QA.S.focusLater = fk; QA.render(); }
    else if (sel && document.activeElement && typeof document.activeElement.setSelectionRange === 'function') { try { document.activeElement.setSelectionRange(sel[0], sel[1], sel[2] || 'none'); } catch (e) { /* no selection */ } }
  };
  // Whether drawing `html` into the region writes over nothing typed: every field of words or figures in it (but `skip`)
  // holds now what the new markup gives the same field, found by what it is of (QA.focusKey's identity); a field the
  // new markup has no longer is nothing written over
  QA.writesOverNothing = (el, html, skip) => {
    if (!el.querySelectorAll || !document.createElement) return true;
    const box = document.createElement('div');
    box.innerHTML = html;
    if (!box.querySelector) return true;
    return Array.prototype.every.call(el.querySelectorAll('input, textarea'), (f) => {
      if (f === skip || f.readOnly || f.type === 'checkbox' || f.type === 'radio' || f.type === 'hidden') return true;      // (one that only shows a value: nothing is typed in it)
      const k = QA.focusKey(f), n = k ? box.querySelector(k.sel) : null;
      if (!n) return true;
      return (f.tagName === 'TEXTAREA' ? n.value : (n.getAttribute('value') || '')) === f.value;
    });
  };
  // (put back now where it can be taken: a key whose control is drawn but not yet able to take the keyboard waits)
  const refocus = (fk) => {
    const R = (fk.region && document.getElementById(fk.region)) || document;
    const all = R.querySelectorAll ? Array.prototype.filter.call(R.querySelectorAll(fk.sel), (x) => !x.disabled) : [];
    if (all.length === fk.of && all[fk.nth] && all[fk.nth].tabIndex < 0 && !all[fk.nth].matches('summary, details > summary')) return false;
    return QA.focusAgain(fk);
  };
  QA.composing = false;
  if (typeof document !== 'undefined' && document.addEventListener) {
    // (the field typed into since the keyboard came to it: the one a redraw leaves alone)
    document.addEventListener('input', (e) => { if (e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName)) QA.S.typed = e.target; }, true);
    ['focusout', 'change'].forEach((ev) => document.addEventListener(ev, (e) => { if (QA.S.typed === e.target) QA.S.typed = null; }, true));
    document.addEventListener('compositionstart', () => { QA.composing = true; });
    document.addEventListener('compositionend', () => { QA.composing = false; QA.render(); });
  }

  // What happens while a person is not looking at it, said to a screen reader in the window's own words: one polite
  // region and one for alerts (index.html), written here alone. A line said once: the same words again within four
  // seconds are not said again; nothing is said of the window's first drawing (the callers say only what changed).
  QA.saidLog = [];
  let saidLast = { text: '', at: 0 };
  // (one queue, said in order, each line written into its region alone and emptied after it is heard, so none is
  // written over another; an alert for what stops the person, the polite region for the rest)
  const sayQueue = [];
  let saying = false;
  const sayNext = () => {
    const x = sayQueue.shift();
    if (!x) { saying = false; return; }
    saying = true;
    const el = document.getElementById(x.alert ? 'sayAlert' : 'sayPolite');
    if (!el) { sayNext(); return; }
    el.textContent = x.text;
    // (heard for as long as its words take, a second at least; then emptied, and the next written)
    setTimeout(() => { el.textContent = ''; setTimeout(sayNext, 120); }, Math.max(1000, 60 * x.text.split(' ').length));
  };
  QA.say = (text, alert) => {
    const t = String(text === null || text === undefined ? '' : text).replace(/\s+/g, ' ').trim();
    if (!t) return false;
    const now = Date.now();
    if (t === saidLast.text && now - saidLast.at < 4000) return false;
    if (sayQueue.some((x) => x.text === t)) return false;
    saidLast = { text: t, at: now };
    QA.saidLog.push((alert ? '! ' : '') + t);
    QA.saidLog.splice(0, Math.max(0, QA.saidLog.length - 20));
    sayQueue.push({ text: t, alert: !!alert });
    if (!saying && typeof document !== 'undefined' && document.getElementById) sayNext();
    return true;
  };
  QA.toastLog = [];
  QA.toast = (text, ms, actions) => {
    QA.S.ui.toast = { text, actions: actions || [] };
    QA.say(text);                                           // (what the line at the foot says, said)
    QA.toastLog.push(text);
    QA.toastLog.splice(0, Math.max(0, QA.toastLog.length - 10));
    QA.render();
    clearTimeout(QA._toastT);
    QA._toastT = setTimeout(() => { QA.S.ui.toast = null; QA.render(); }, ms || 5000);
  };
  QA.fail = (e) => { if (!(e && e.quiet)) QA.toast((e && e.message) || String(e), 7000); };
  // A preset's name as the program keeps it (app/controller.py save_preset): runs of spaces as one, none at either end,
  // 60 characters at most; the window compares and says the name by it (tests/test_window_js.py feeds both the same cases)
  QA.nameAsKept = (x) => String(x || '').split(/\s+/).filter(Boolean).join(' ').slice(0, 60);

  // Change a setting: PATCH it, then show the new settings and changes at once (the state stream follows).
  QA.set = async (group, key, value) => { const body = {}; body[group] = {}; body[group][key] = value; return QA.setMany(body, group, key, value); };
  // Change several settings in one PATCH ({group: {key: value}}), all or none: a refusal is put under the control it
  // names (group.key: …), else under the first one written
  // A reply that carries settings installed whole: the settings, their changes, the stamps and history where it has
  // them, and the converter run's plan made for those settings (none in the reply: the plan cleared, so no hint counts
  // the plan of the settings before). PATCH /settings, Undo, Redo, Defaults and Revert answer this way (0.31.0)
  QA.takeSettings = (r) => {
    if (!QA.S.server || !r || !r.settings) return;
    QA.S.server.settings = r.settings;
    QA.askedDrawn();
    if (r.changes) QA.S.server.changes = r.changes;
    if (r.stamps) QA.S.server.stamps = r.stamps;
    if (r.history) QA.S.server.history = r.history;
    if (QA.S.server.dac) QA.S.server.dac.plan = r.dacPlan || {};
    if (r.needs) QA.S.server.needs = r.needs;
  };
  // (fix 2, item 3) each field's latest edit by number: a write's answer decides its field's error only while no newer
  // edit of that field (sent, or refused in the window) has come since
  QA._rev = {};
  QA.bumpRev = (key) => { QA._rev[key] = (QA._rev[key] || 0) + 1; return QA._rev[key]; };
  QA.revOf = (key) => QA._rev[key] || 0;
  // The value last asked for of each setting while its write is on its way ({'group.key': {v, by: the write, answered}}): what a
  // choice is judged by when it is pressed (main.js pressChoice), and what a pulldown drawn again meanwhile shows. It ends when
  // the write is refused, or with the first settings to come after its answer
  QA.S.asked = {};
  QA.askedDrawn = () => { Object.keys(QA.S.asked).forEach((gk) => { if (QA.S.asked[gk].answered) delete QA.S.asked[gk]; }); };
  QA.valueNow = (g, k) => (QA.S.asked[g + '.' + k] ? QA.S.asked[g + '.' + k].v : ((QA.settings() || {})[g] || {})[k]);
  // every settings change under way, until it is answered or its time is up (QA.settled waits for them: the hookup sheet's Confirm does)
  QA._pending = new Set();
  QA.settled = async () => { while (QA._pending.size) await Promise.allSettled(Array.from(QA._pending)); };
  QA.setMany = (body, group, key, value) => written(() => setManyNow(body, group, key, value));
  const setManyNow = async (body, group, key, value) => {
    if (group === undefined) {
      group = Object.keys(body)[0]; key = Object.keys(body[group])[0]; value = body[group][key];
    }
    const mine = (QA._setSeq = (QA._setSeq || 0) + 1);       // (a reply that comes after a later change's is not drawn over it)
    const revs = {};
    Object.keys(body).forEach((g) => Object.keys(body[g]).forEach((k) => { revs[g + '.' + k] = QA.revOf(g + '.' + k); QA.S.asked[g + '.' + k] = { v: body[g][k], by: mine }; })); QA.planWaits();
    const asked = (fn) => Object.keys(revs).forEach((gk) => { const a = QA.S.asked[gk]; if (a && a.by === mine) fn(gk, a); });
    try {
      const r = await QA.patch('/api/v1/settings', body);
      asked((gk, a) => { a.answered = true; });
      // (each field's error put right by its own latest write, whatever was sent since for other fields)
      Object.keys(revs).forEach((key) => { if (QA.revOf(key) === revs[key]) delete QA.S.ui.fieldErr[key]; });
      if (mine !== QA._setSeq) { QA.render(); return r; }
      QA.S.ui.revertErr = {};                                    // (a refused Undo's reason: of the settings as they were)
      QA.takeSettings(r);
      if (r.liveStopped) QA.toast('Continuous mode stopped: ' + r.liveStopped, 7000);
      QA.render();
      return r;
    } catch (e) {
      asked((gk) => { delete QA.S.asked[gk]; });
      // the reason stays under the control until it is changed, and the toast names the control
      // (the setting a refusal names, where it is one of those sent; one not sent, named by its label: "Stop frequency: …";
      // never its key)
      const said = String((e && e.message) || e), named = /^(\w+)\.(\w+):\s*/.exec(said);
      const lab = (g, k) => { const f = QA.S.schema && QA.S.schema.groups[g] && QA.S.schema.groups[g][k]; return f && f.label ? f.label : ''; };
      let other = '';
      if (named && body[named[1]] && named[2] in body[named[1]]) { group = named[1]; key = named[2]; value = body[group][key]; } else if (named) other = lab(named[1], named[2]);
      const sch = QA.S.schema && QA.S.schema.groups[group] && QA.S.schema.groups[group][key];
      if ((group + '.' + key) in revs && QA.revOf(group + '.' + key) !== revs[group + '.' + key]) return null;   // (a newer edit decides)
      const why = (other ? other + ': ' : '') + said.replace(/^\w+\.\w+:\s*/, '');
      // (held while a job runs, 409 busy: nothing is wrong with what was typed, so the control is drawn again at its true value)
      // (nor while the settings from before a sequence are not back; the limits are drawn beside the results)
      const held = !!e && (e.code === 'busy' || e.code === 'settings_not_back');
      QA.S.ui.fieldErr[group + '.' + key] = Object.assign({ text: why.charAt(0).toUpperCase() + why.slice(1) + (/[.!?]$/.test(why) ? '' : '.') + ' Not changed.' }, held ? {} : { typed: String(value) });
      if (held) ['panels', 'sheet', 'moreLimits'].forEach(QA.forget);
      QA.toast((sch && sch.label ? sch.label + ': ' : '') + why, 7000);
      QA.render();
      return null;
    }
  };
  // Settings put back to their defaults (a row's Reset, a card's Reset card: keys, "group.key"), which the app works out: POST
  // /settings/defaults in place of the PATCH, and otherwise as a change by hand is made. It is the latest edit of each of its
  // settings, and has its turn among the writes: a reply that comes after a later change's is not drawn over it, a setting's
  // refusal goes only where nothing newer was done to it, a refusal of another setting stays, and continuous mode stopped by
  // it is said. A refusal of the whole is said at the foot
  // The default of a setting where the rest of its group is G: the schema's, but for one that hangs on another setting (the app's
  // table, GET /schema, defaultWhen: the window with an external source, a list of levels in volts). What Reset puts in: the
  // app's own default_in decides it
  QA.defaultIn = (g, k, G) => {
    const S = ((QA.S.schema || {}).groups || {})[g] || {}, is = (x) => (G && G[x] !== undefined ? G[x] : (S[x] || {}).default);
    const row = (((QA.S.schema || {}).defaultWhen || {})[g + '.' + k] || []).find((r) => Object.keys(r.when).every((x) => is(x) === r.when[x]));
    return row ? row.default : (S[k] || {}).default;
  };
  // Whether the app takes the default of a setting beside the rest of its group, G, at a sample rate (app/settings.py, check_consistency).
  // stuck: it does not, and the line of the setting names the default without a Reset; say: why, or what to change first; left: Reset
  // card leaves the setting out too, and why, or how (what makes room for its default): what its button then says of it; also: the settings that a reset takes with it.
  // A file, a noise and listening have no frequency, so theirs has no row and may be one that a tone may not have
  const TONE_TOP = { gen: 0.45, trend: 0.475 };             // (of the sample rate)
  // The settings of these pages of which the app takes the first only below the second
  const ENDS = [['start', 'stop']], RISING = { noise: [['lo', 'hi']], xtalk: ENDS, cmrr: ENDS, zout: ENDS,
    imd: [['f1', 'f2'], ['tf1', 'tf2'], ['tf2', 'tf3'], ['fStart', 'fStop'], ['from', 'to'], ['fromV', 'toV'], ['fromW', 'toW']] };
  // What stands in the way of the dac group as G, the other groups as in S: every rule of check_consistency that looks at a setting of the
  // group and that a reset can meet, each as the setting to lower and its limit (every one is an upper one). The band edge ends at 0.45 of the capture
  // rate and, in PCM, at half the stream's rate; the two sweeps that a DAC plays stop below 0.45 of the one and 0.49 of the other, and from the
  // analyzer's generator below 0.98 of half the analyzer's rate. The sweeps' settings are on their own pages, and count whether a row shows them
  // or not. tests/test_ui_rules_phase3_e_resets.py holds this to the app's check
  const dacStops = (G, S, rate) => {
    const digital = QA.DAC_DIGITAL.indexOf(G.source) >= 0, pcm = digital && G.format === 'PCM', read = 0.45 * G.capture, out = [];
    const name = (g, k) => QA.S.schema.groups[g][k].label, hz = (x) => +x.toPrecision(9) + ' Hz';
    const edge = pcm ? Math.min(read, G.rate / 2) : read, top = digital ? (pcm ? Math.min(read, 0.49 * G.rate) : read) : rate / 2 * 0.98;
    if (+G.bandEdge > edge + 1e-6) out.push({ byRate: edge < read, words: name('dac', 'bandEdge') + ' to ' + hz(edge) + ' or less' });
    ['tvf', 'xtalk'].forEach((g) => { if (+S[g].stop >= top) out.push({ byRate: digital && top < read, words: name(g, 'stop') + ' on the ' + QA.titles[g] + ' page to below ' + hz(top),
      more: g === 'tvf' && S.tvf.pts === 'Custom' ? name(g, 'stop') + ' is hidden there while ' + name(g, 'pts') + ' is ' + QA.termChoice(g, 'pts', 'Custom') + '.' : '' }); });
    return out;
  };
  // (S: all the settings, on a page. In a step of a sequence there is none: the source, the format and the two rates are the project's, which Use
  // project puts back, and what does not fit together yet is said by Check, never by a reset refused)
  QA.resetGuard = (g, k, G, rate, def, S) => {
    if (g === 'gen' && (k === 'on' || k === 'period')) return { stuck: !(k === 'on' ? def < G.period : G.on < def) };
    if (k === 'signal' && TONE_TOP[g] && G.freq >= TONE_TOP[g] * rate) return { also: ['freq'] };
    const p = (RISING[g] || []).find(([a, b]) => (k === a && !(def < G[b])) || (k === b && !(G[a] < def)));
    if (p) return { stuck: true, say: 'Change ' + QA.S.schema.groups[g][p[k === p[0] ? 1 : 0]].label + ' first' };
    if (g === 'dac' && S) {
      const no = dacStops(Object.assign({}, G, { [k]: def }), S, rate), w = no.map((x) => x.words);
      if (!no.length) return {};
      // (the rate that a default format of PCM comes back to is not on the page while the format is DSD: named, as it sets the limit)
      const how = 'lower ' + (w.length > 1 ? w.slice(0, -1).join(', ') + ', and ' : '') + w[w.length - 1], more = no.map((x) => x.more).filter(Boolean)
        .concat(k === 'format' && no.some((x) => x.byRate) ? [QA.S.schema.groups.dac.rate.label + ' stays at ' + +(G.rate / 1000).toPrecision(9) + ' kHz.'] : []);
      return { stuck: true, left: true, say: 'To reset, ' + how + (more.length ? '. ' + more.join(' ') : ''), how: [how + '.'].concat(more).join(' ') };
    }
    // (two equal loads are stored, and the run is then refused: app/zout.py, problem)
    return g === 'zout' && k === 'load2' && def === QA.loadOhms() ? { stuck: true, left: true, say: 'The same as the first load', why: 'its default is the same as the first load' } : {};
  };
  // The settings that Reset card leaves out, [[name, why, how]], in sentences: 'will not be', 'cannot be' or 'was not' reset
  QA.leftOut = (left, is) => left.map(([name, why, how]) => name + ' ' + is + ' reset' + (how ? (is === 'cannot be' ? ' yet' : '') + '. To reset it, ' + how : ': ' + why + '.')).join(' ');
  // What Reset card resets of a card's settings `keys`, and what it leaves out, each with why or how: {keys, left: [{k, why, how}]}
  QA.cardResets = (g, keys, G, rate, S) => {
    const def = (k) => QA.defaultIn(g, k, G), guard = (k, now) => QA.resetGuard(g, k, now, rate, def(k), S), all = Object.assign({}, G);
    keys.forEach((k) => { all[k] = def(k); });
    let now = G, rest = keys.filter((k) => guard(k, G).left);
    if (g === 'dac') {
      // (they are reset together, and one may make room for another: the band edge for the capture rate. Each that the app takes with those
      // before it is one more, until none is)
      if (!dacStops(all, S, rate).length) rest = [];
      else {
        rest = keys.slice();
        for (let n = -1; n !== rest.length;) { n = rest.length; rest = rest.filter((k) => { if (guard(k, now).left) return true; now = Object.assign({}, now, { [k]: def(k) }); return false; }); }
      }
    }
    const out = keys.filter((k) => rest.indexOf(k) < 0);
    out.slice().forEach((k) => (guard(k, G).also || []).forEach((x) => { if (out.indexOf(x) < 0) out.push(x); }));      // (a hidden one that the app would refuse the card's reset for)
    return { keys: out, left: rest.map((k) => { const no = guard(k, now); return { k, why: no.why || '', how: no.how || '' }; }) };
  };
  const counted = (p) => { QA._pending.add(p); p.then(() => QA._pending.delete(p), () => QA._pending.delete(p)); return p; };
  const written = (send) => { inQueue = false; const p = send(); return inQueue ? p : counted(p); };      // (one in the queue is counted there)
  QA.resetKeys = (keys) => written(() => resetNow(keys));
  const resetNow = async (keys) => {
    const mine = (QA._setSeq = (QA._setSeq || 0) + 1), S = QA.S.schema ? QA.S.schema.groups : {}, revs = {}, left = {};
    // (each group as the reset leaves it, the changes still on their way made: what a default that hangs on another setting goes by.
    // It is only for what a control shows meanwhile: the app works out what is stored, after those changes, and its answer says it)
    keys.forEach((gk) => { const [g, k] = gk.split('.'); (left[g] = left[g] || Object.fromEntries(Object.keys(S[g] || {}).map((x) => [x, QA.valueNow(g, x)])))[k] = ((S[g] || {})[k] || {}).default; });
    keys.forEach((gk) => {
      const [g, k] = gk.split('.'), f = (S[g] || {})[k];
      revs[gk] = QA.bumpRev(gk);
      if (f && g !== 'limits') QA.S.asked[gk] = { v: QA.defaultIn(g, k, left[g]), by: mine };      // (a limit's default hangs on the project: the app says it)
    });
    QA.planWaits();
    const asked = (fn) => keys.forEach((gk) => { const a = QA.S.asked[gk]; if (a && a.by === mine) fn(gk, a); });
    try {
      const r = await QA.post('/api/v1/settings/defaults', { keys });
      asked((gk, a) => { const [g, k] = gk.split('.'); a.answered = true; if (r && r.settings) a.v = r.settings[g][k]; });
      keys.forEach((gk) => { if (QA.revOf(gk) === revs[gk]) delete QA.S.ui.fieldErr[gk]; });
      if (mine !== QA._setSeq) { QA.render(); return r; }
      QA.S.ui.revertErr = {};
      QA.takeSettings(r);
      if (r.liveStopped) QA.toast('Continuous mode stopped: ' + r.liveStopped, 7000);
      QA.render();
      return r;
    } catch (e) {
      asked((gk) => { delete QA.S.asked[gk]; });
      QA.fail(e);
      return null;
    }
  };
  // The plan of the next run (GET /state's dac.plan) is of the settings as the app has them: while a change of one that it reads for the
  // offsets of Low-level signals is on its way, the lines that it gives are out of sight, their room kept (app.css, .by-plan), so that no
  // figure stands under a value it is not of
  QA.planWaits = () => {
    const p = document.getElementById('panels'), waits = Object.keys(QA.S.asked).some((gk) => /^(dac|lowlevel)\./.test(gk));
    if (p && p.dataset) { if (waits) p.dataset.planWaits = '1'; else delete p.dataset.planWaits; }
  };
  return QA;
})();
