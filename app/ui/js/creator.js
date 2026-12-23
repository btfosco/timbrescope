'use strict';
// The recipe creator: a sheet over the window, opened from the welcome screen (no project open) or the Recipes page.
// It holds a draft recipe in the form a recipe file keeps (docs/api.md, Recipes) and shows, for the step that is open,
// every run and analysis setting of its measurement with that page's own panels (panels.js, creator mode). Every field
// starts at the app's defaults (the schema's), or, for a step that leaves the rest as the page stands, at the page's
// values now. After every change the app checks the draft (POST /api/v1/recipes/check): its problems, a step's words at
// a level, what a value worked out at run time comes to, and the change summary all come from that answer. The window
// never fills a placeholder or works a level out itself. Clicks come through main.js (QA.on), which calls QA.creator.
(() => {
  const QA = window.QA, esc = QA.esc;
  const C = QA.creator = {};
  const clone = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const has = (o, k) => !!o && typeof o === 'object' && Object.prototype.hasOwnProperty.call(o, k);
  const LEVEL_UNITS = ['V', 'mV', 'dBV', 'W', 'mW'];
  const INPUT_UNITS = ['V', 'mV', 'dBV'];                                           // the generator plays volts: no power on the input side
  const sideOf = (lv) => (lv && lv.side) || 'output';                               // a level is the device's output level unless it says input
  const unitsFor = (lv) => (sideOf(lv) === 'input' ? INPUT_UNITS : LEVEL_UNITS);
  const settingSide = (g, k) => ((QA.S.schema && QA.S.schema.levelSides) || {})[g + '.' + k] || null;   // output | input | null (not a level)
  const STATED = { V: 'volts', mV: 'mv', dBV: 'dbv', W: 'watts', mW: 'mw' };       // the key a choice states its level under, by unit
  const isTok = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);    // a value the step works out when it runs
  const isLevelTok = (v) => isTok(v) && LEVEL_UNITS.indexOf(v.level) >= 0;
  // Settings in volts or dBV that are not a level the step plays, so Follow the level isn't offered beside them:
  // dbrVal, the reference dBr readings are shown against; trigV, the scope's trigger level; silence, what Switching
  // transients takes for quiet; settleFloor, the floor a sweep's settling waits for.
  const FOLLOW_NOT = ['dbrVal', 'trigV', 'silence', 'settleFloor'];
  const lvFmt = (x, u) => String(+(+x).toPrecision(4)) + ' ' + u;                    // a level as the app words it: 1 V, 0.5 V, 1 mW
  // The tool's words for a choice, from its level alone: the unit it reads best in (0.001 W is 1 mW, 500 mV is 0.5 V) and,
  // when every step that follows the level runs into one load the recipe names, what it comes to into that load.
  const tidyLevel = (x, u) => (u === 'W' && x < 1 ? [x * 1000, 'mW'] : u === 'mW' && x >= 1000 ? [x / 1000, 'W'] : u === 'V' && x < 0.1 ? [x * 1000, 'mV'] : u === 'mV' && x >= 100 ? [x / 1000, 'V'] : [x, u]);
  const refersTo = (st, n) => Object.keys(st.settings || {}).some((g) => { const G = st.settings[g]; return G && typeof G === 'object' && Object.keys(G).some((k) => isLevelTok(G[k]) && (G[k].param || 'level') === n); });
  const loadFollowing = (draft, n) => { let cur = null; const seen = []; (draft.steps || []).forEach((st) => { if (st.load) cur = +st.load; if (refersTo(st, n) && seen.indexOf(cur) < 0) seen.push(cur); }); return seen.length === 1 && seen[0] > 0 ? seen[0] : null; };
  const fmt3 = (x, u) => String(+(+x).toPrecision(3)) + ' ' + u;
  const levelWords = (draft, n, x, u) => {
    const [tx, tu] = tidyLevel(+x, u), short = lvFmt(tx, tu), R = loadFollowing(draft, n);
    let label = short;
    if (R && (tu === 'W' || tu === 'mW')) label += ' (' + fmt3(Math.sqrt((tu === 'W' ? tx : tx / 1000) * R), 'V') + ' into ' + QA.ohms(R) + ')';
    else if (R && (tu === 'V' || tu === 'mV')) { const v = tu === 'V' ? tx : tx / 1000; label += ' (' + fmt3(...tidyLevel(v * v / R, 'W')) + ' into ' + QA.ohms(R) + ')'; }
    return { label, short, x: tx, u: tu };
  };
  const ruleShort = (label) => { const t = String(label || '').replace(/\s*\([^)]*\)/g, '').trim(); return t ? t[0].toLowerCase() + t.slice(1) : ''; };
  const sch = (g) => (QA.S.schema && QA.S.schema.groups[g]) || {};
  const cur = () => QA.S.ui.creator || null;
  const title = (m) => (m === 'rest' ? 'Timed rest' : QA.titles[m] || m);
  // the measurement's page as a choice and a sentence name it (a timed rest has none)
  const pageOf = (m) => (QA.titles[m] ? 'the ' + QA.titles[m] + ' page' : 'the measurement’s page');
  const sentence = (t) => { const s = String(t || '').trim(); return s ? s.charAt(0).toUpperCase() + s.slice(1) + (/[.!?…]$/.test(s) ? '' : '.') : ''; };
  const show = (v) => (v === null || v === undefined ? 'nothing' : isTok(v) ? 'a value worked out when it runs' : typeof v === 'boolean' ? (v ? 'On' : 'Off') : String(v));
  const MAX_STEPS = 40;

  // (0.52.0) a timed rest: a name and its length, nothing else (recipes.check)
  C.blankStep = (meas) => (meas === 'rest' ? { name: '', meas: 'rest', seconds: 120 }
    : { name: '', meas: meas || 'thd', settings: {}, preset: '', load: null, ask: '', note: '', limit: null, onFail: 'continue', base: 'defaults' });
  C.blank = () => ({ name: '', about: '', needs: '', session: { dut: 'device' }, steps: [C.blankStep()] });
  const fresh = (mode) => ({ mode, id: null, original: null, originalId: null, originalName: '', fileName: '', draft: C.blank(), open: 0, check: null, checkRev: -1, checkErr: null, rev: 0,
    ask: null, err: null, picks: {}, menuOpen: {}, origin: QA.S.server && QA.S.server.project ? 'project' : 'welcome', fieldErr: {}, summary: 'defaults', addMeas: 'thd', follow: '', copyFrom: '',
    nameTyped: false, cancelArm: false, initial: '' });

  // A recipe as the creator holds it: the file's form. Whatever the app adds for reading (its id and file, the words at a
  // level, the templates beside them) is taken off; a template, where one came, is put back in place of the words.
  const DROP = ['id', 'kind', 'file', 'order', 'made', 'changed', 'builtin', 'format', 'version', 'picks', 'levelText', 'aboutTpl', 'needsTpl', 'beforeTpl'];
  const asDraft = (raw) => {
    const d = clone(raw) || {};
    if (typeof d.aboutTpl === 'string') d.about = d.aboutTpl;
    if (typeof d.needsTpl === 'string') d.needs = d.needsTpl;
    if (typeof d.beforeTpl === 'string') d.before = d.beforeTpl;
    DROP.forEach((k) => { delete d[k]; });
    d.name = String(d.name || '');
    d.about = String(d.about || '');
    d.needs = String(d.needs || '');
    if (d.before !== undefined) d.before = String(d.before || '');
    d.session = d.session && typeof d.session === 'object' ? d.session : {};
    if (!d.levels || typeof d.levels !== 'object' || !Object.keys(d.levels).length) delete d.levels;
    d.steps = (Array.isArray(d.steps) ? d.steps : []).map((st) => {
      const x = Object.assign({}, st);
      if (typeof x.nameTpl === 'string') x.name = x.nameTpl;
      if (typeof x.askTpl === 'string') x.ask = x.askTpl;
      x.settings = x.settings && typeof x.settings === 'object' ? x.settings : {};
      Object.keys(x.settingsTpl || {}).forEach((g) => { Object.keys(x.settingsTpl[g] || {}).forEach((k) => { (x.settings[g] = x.settings[g] || {})[k] = x.settingsTpl[g][k]; }); });
      ['title', 'nameTpl', 'askTpl', 'settingsTpl'].forEach((k) => { delete x[k]; });
      return x;
    });
    if (!d.steps.length) d.steps = [C.blankStep()];
    return d;
  };
  const defaultPicks = (d) => { const out = {}; Object.keys(d.levels || {}).forEach((n) => { out[n] = d.levels[n].default; }); return out; };
  // The preview's picks, kept to the levels and choices the draft has now
  const picksNow = (c) => {
    const L = c.draft.levels || {}, out = {};
    Object.keys(L).forEach((n) => { const p = c.picks[n]; out[n] = (L[n].choices || []).some((x) => x.id === p) ? p : L[n].default; });
    c.picks = out;
    return out;
  };

  // An entry an input level can't take (R7): one taken from the rated output, held the same as a level of the device's
  // output, or held at the same power as another level (whichever side that is: a power can't be set at an input). Those
  // are the output's quantities; an input level is what the generator plays. Nothing a person could retype: they are set
  // aside, never refused as a power typed in watts is.
  const outputOnly = (ch, L) => has(ch, 'rated') || (has(ch, 'same') && (ch.keep === 'W' || sideOf(L[ch.same]) !== 'input'));
  // While a level is the device's input, the entries it can't take are set aside: kept by the creator, not in the recipe
  // (so neither the check nor Save sees them, and the card can't offer them), and brought back where they were once it
  // is the device's output again (or the level an entry is held the same as is an input level too). A default entry set
  // aside hands the dot to the first one left, and gets it back with them; so does the tick to run at each entry, when
  // fewer than two are left. Words for what moved, or ''.
  const sortAside = (c) => {
    const L = c.draft.levels || {}, A = c.aside || (c.aside = {}), said = [];
    Object.keys(A).forEach((n) => { if (!L[n]) delete A[n]; });
    Object.keys(L).forEach((n) => {
      const lv = L[n], list = lv.choices || (lv.choices = []), a = A[n] || { list: [], def: null, auto: null, every: false };
      a.list = a.list.filter((x) => !has(x.ch, 'same') || L[x.ch.same]);     // held the same as a level since taken away: gone with it
      // back: those the level can take now, in their places
      const takes = (ch) => sideOf(lv) !== 'input' || !outputOnly(ch, L);
      const back = a.list.filter((x) => takes(x.ch) && !list.some((y) => y.id === x.ch.id));
      if (back.length) {
        back.sort((x, y) => x.j - y.j).forEach((x) => list.splice(Math.min(x.j, list.length), 0, x.ch));
        a.list = a.list.filter((x) => back.indexOf(x) < 0);
        if (a.def && lv.default === a.auto && list.some((y) => y.id === a.def)) lv.default = a.def;
        if (a.every && list.length > 1 && !c.draft.every) c.draft.every = n;
        said.push('“' + back.map((x) => x.ch.label).join('”, “') + '” back in “' + lv.label + '”');
      }
      // aside: those it can't take while it is the input (never all of them: the side isn't switched then)
      const out = list.map((ch, j) => ({ ch, j })).filter((x) => !takes(x.ch));
      if (out.length && out.length < list.length) {
        out.slice().reverse().forEach((x) => list.splice(x.j, 1));
        a.list = a.list.concat(out);
        if (out.some((x) => x.ch.id === lv.default)) { a.def = lv.default; lv.default = list[0].id; a.auto = lv.default; }
        if (c.draft.every === n && list.length < 2) { delete c.draft.every; a.every = true; }
        said.push('“' + out.map((x) => x.ch.label).join('”, “') + '” set aside: an input level can’t take an entry from the rated output, held the same as an output level, or at another level’s power. '
          + (out.length === 1 ? 'It comes' : 'They come') + ' back when This level is says the device’s output again');
      }
      if (a.list.length) A[n] = a; else delete A[n];
    });
    return said.length ? said.join('. ') + '.' : '';
  };

  // -- opening and closing ---------------------------------------------------------------------------------------------------
  const load = async (c, id, copy) => {
    let raw;
    try { raw = await QA.get('/api/v1/recipes/' + id, { raw: 1 }); } catch (e) { QA.fail(e); return false; }
    const d = asDraft(raw);
    if (copy) { d.name = c.nameTyped && String(c.draft.name || '').trim() ? c.draft.name : raw.name + ', copy'; d.from = raw.name; }
    Object.assign(c, { draft: d, original: asDraft(raw), originalId: raw.id, originalName: raw.name, copyFrom: copy ? raw.id : '', open: 0, picks: defaultPicks(d), fieldErr: {}, menuOpen: {}, ask: null, err: null, aside: {} });
    sortAside(c);
    return true;
  };
  // {}: a new recipe from the defaults; {from: id}: a copy of any recipe, nothing saved until Save; {edit: id}: one of yours
  C.open = async (opt) => {
    const o = opt || {}, c = fresh(o.edit ? 'edit' : 'new');
    c.id = o.edit || null;
    const src = o.edit || o.from;
    if (src && !(await load(c, src, !o.edit))) return null;
    c.initial = JSON.stringify(c.draft);
    QA.S.ui.creator = c;
    schedule(c, 0);
    QA.render();
    return c;
  };
  // A recipe from a file, not saved yet (From a file, or an import whose name is taken): ask is the question to put
  C.openImport = (recipe, ask, fileName) => {
    const c = fresh('import');
    Object.assign(c, { draft: asDraft(recipe), original: asDraft(recipe), fileName: fileName || '', ask: ask || null });
    sortAside(c);
    c.picks = defaultPicks(c.draft);
    c.initial = JSON.stringify(c.draft);
    QA.S.ui.creator = c;
    schedule(c, 0);
    QA.render();
    return c;
  };
  C.dirty = (c) => !!c && JSON.stringify(c.draft) !== c.initial;
  // Cancel: with changes made, it asks once in place (click again), as Delete does
  C.close = (force) => {
    const c = cur();
    if (!c) return;
    if (!force && C.dirty(c) && !c.cancelArm) {
      c.cancelArm = true;
      QA.render();
      setTimeout(() => { if (cur() === c && c.cancelArm) { c.cancelArm = false; QA.render(); } }, 5000);
      return;
    }
    clearTimeout(checkT);
    QA.S.ui.creator = null;
    QA.render();
  };
  C.copyFrom = async (v) => {
    const c = cur();
    if (!c) return;
    if (v === '*file') { QA.render(); await C.fromFile(); return; }
    if (!v) {
      const name = c.nameTyped ? c.draft.name : '';
      Object.assign(c, { draft: C.blank(), original: null, originalId: null, originalName: '', copyFrom: '', mode: 'new', picks: {}, open: 0, fieldErr: {}, aside: {} });
      c.draft.name = name;
      C.changed();
      return;
    }
    if (await load(c, v, true)) { if (c.mode === 'import') c.mode = 'new'; C.changed(); }
  };
  C.fromFile = async () => {
    const st = QA.S.server;
    let d, r;
    try { d = await QA.post('/api/v1/dialog', { kind: 'open', types: ['Sequences (*.json)'], start: st.recipeFolder || st.app.dataDir }); } catch (e) { QA.fail(e); return null; }
    if (!d || !d.path) return null;
    try { r = await QA.post('/api/v1/recipes/import', { path: d.path, save: false }); } catch (e) { QA.fail(e); return null; }
    return C.openImport(r.recipe, null, d.path.split('/').pop());
  };

  // -- checking: after every change, the app's answer (an answer for an older draft is dropped) --------------------------------
  let checkT = 0;
  const schedule = (c, ms) => { clearTimeout(checkT); checkT = setTimeout(() => { runCheck(c); }, ms); };
  C.changed = () => {
    const c = cur();
    if (!c) return;
    c.rev += 1;
    c.cancelArm = false;
    c.err = null;
    schedule(c, 250);
    QA.render();
  };
  // The draft as the API takes it
  // (a level's custom is a unit or left out: an empty one, from a draft made before, is left out)
  C.body = (c) => {
    const d = clone(c.draft);
    // each instruction's lines (each a step of its prompt, a first line ending in a colon its heading), trimmed, the
    // empty ones dropped
    (d.steps || []).forEach((st) => { if (typeof st.ask === 'string') st.ask = st.ask.split('\n').map((x) => x.trim()).filter(Boolean).join('\n'); });
    if (d.levels && !Object.keys(d.levels).length) delete d.levels;
    Object.keys(d.levels || {}).forEach((n) => { const L = d.levels[n]; if (L && typeof L === 'object' && (L.custom === '' || L.custom === null)) delete L.custom; });
    return d;
  };
  const runCheck = async (c) => {
    if (cur() !== c) return;
    const rev = c.rev, body = { recipe: C.body(c), levels: picksNow(c) };
    if (c.originalId) body.original = c.originalId; else if (c.original) body.original = c.original;
    if (c.mode === 'edit') body.editing = c.id;
    try {
      const r = await QA.post('/api/v1/recipes/check', body);
      if (cur() === c && c.rev === rev) { c.check = r; c.checkRev = rev; c.checkErr = null; QA.render(); }
    } catch (e) {
      if (cur() === c && c.rev === rev) { c.checkErr = (e && e.message) || String(e); c.checkRev = rev; QA.render(); }
    }
  };
  // The app's answer is for the draft as it is now (not an older one, and the last check didn't fail)
  C.checked = () => { const c = cur(); return !!c && !!c.check && c.checkRev === c.rev && !c.checkErr; };
  // fn with the app's answer for the draft as it is now: at once when it is there, else after checking now
  const withAnswer = (c, fn) => {
    if (C.checked()) return fn();
    clearTimeout(checkT);
    return runCheck(c).then(() => (cur() === c ? fn() : null));
  };

  // -- what a step would run with, and where each value comes from --------------------------------------------------------
  const presetOf = (step) => (step.preset ? (((QA.S.server.presets || {})[step.meas]) || []).find((p) => p.name === step.preset) || null : null);
  // What a step that sets its own level plays beside it in place of the page's (the schema's alone: no other levels or
  // frequencies, no shaping, the analyzer's tones), for the settings neither it nor its saved setup sets; {} for a step
  // that leaves its level to the page
  const aloneOf = (step) => {
    const m = step.meas, own = (step.settings || {})[m] || {}, A = ((QA.S.schema && QA.S.schema.alone) || {})[m] || {};
    if (!Object.keys(own).some((k) => settingSide(m, k))) return {};
    const pre = presetOf(step), out = {};
    Object.keys(A).forEach((k) => { if (!has(own, k) && !(pre && has(pre.settings || {}, k))) out[k] = A[k]; });
    return out;
  };
  // A noise step with a limit of its own grades the noise level, in dBV, whatever grade the page has, unless the step's
  // settings or its saved setup set The limit grades (the app's step_patch): true where the step's limit so sets it
  const limitSetsGrade = (step) => step.meas === 'noise' && typeof step.limit === 'number' && !has((step.settings || {}).noise, 'grade')
    && !(presetOf(step) && has(presetOf(step).settings || {}, 'grade'));
  const preview = (c, i, g, k) => { const cs = c.check && c.check.steps && c.check.steps[i]; return cs && cs.preview && cs.preview[g] ? cs.preview[g][k] : undefined; };
  // the page as it stands (the app's settings with no project open), or the defaults; its saved setup; its own values
  C.merged = (c, i) => {
    const step = c.draft.steps[i], m = step.meas, f = sch(m), S = clone(QA.S.server.settings);
    if (!S[m]) return S;
    // the load connected when the step runs, as the run connects it (the controller's LV.with_load): the step's own, else
    // the one the latest earlier step connected (none after a step that takes the load off); a level in watts is into it
    if (S.session && S.session.dut === 'device') {
      let load = null, cur = +S.session.load || 0;
      c.draft.steps.slice(0, i + 1).forEach((st) => {
        if (st.load !== null && st.load !== undefined && +st.load > 0) load = cur = +st.load;
        else if (st.noLoad && cur > 0) load = cur = 0;
      });
      if (load !== null && load > 0) {
        if (!(+S.session.ratedLoad)) S.session.ratedLoad = +S.session.load > 0 ? +S.session.load : -1;
        S.session.load = load;
      } else if (load === 0) { S.session.load = 0; S.session.loadWatts = 0; }
    }
    if ((step.base || 'page') === 'defaults') Object.keys(f).forEach((k) => { if (f[k].kind === 'run' || f[k].kind === 'analysis') S[m][k] = clone(f[k].default); });
    const pre = presetOf(step);
    if (pre) Object.keys(pre.settings || {}).forEach((k) => { if (has(S[m], k)) S[m][k] = clone(pre.settings[k]); });
    const alone = aloneOf(step);
    Object.keys(alone).forEach((k) => { if (has(S[m], k)) S[m][k] = clone(alone[k]); });
    if (limitSetsGrade(step) && has(S.noise, 'grade')) S.noise.grade = 'Level';
    const own = step.settings || {};
    Object.keys(own).forEach((g) => {
      if (!S[g] || !isTok(own[g])) return;
      Object.keys(own[g]).forEach((k) => {
        const v = own[g][k];
        if (!isTok(v)) { S[g][k] = clone(v); return; }
        const p = preview(c, i, g, k);
        if (typeof p === 'number' && isFinite(p)) S[g][k] = p;
      });
    });
    return S;
  };
  // Which step of the recipe copied each step of the draft stands for: by measurement and name, as the change summary
  // pairs them (the longest run in common; between two such, steps in equal numbers are taken in order).
  C.pairs = (c) => {
    const out = {};
    if (!c.original) return out;
    const a = (c.original.steps || []).map((s) => s.meas + '|' + (s.name || '')), b = c.draft.steps.map((s) => s.meas + '|' + (s.name || ''));
    const n = a.length, m = b.length, L = [];
    for (let i = 0; i <= n; i++) L.push(new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const anchors = [];
    for (let i = 0, j = 0; i < n && j < m;) {
      if (a[i] === b[j]) { anchors.push([i, j]); i += 1; j += 1; } else if (L[i + 1][j] >= L[i][j + 1]) i += 1; else j += 1;
    }
    anchors.push([n, m]);
    let pi = 0, pj = 0;
    anchors.forEach(([ai, bj]) => {
      if (ai - pi === bj - pj) for (let x = 0; x < ai - pi; x++) out[pj + x] = pi + x;
      if (ai < n && bj < m) out[bj] = ai;
      pi = ai + 1;
      pj = bj + 1;
    });
    return out;
  };
  const unsetWords = (base, m) => (base === 'defaults' ? 'Reset it to the app’s default' : 'Leave it as set on ' + pageOf(m));
  // What panels.js asks of the creator while it draws a step's panels
  C.ctx = (c, i) => {
    const step = c.draft.steps[i], m = step.meas, base = step.base || 'page', own = step.settings || {};
    const j = C.pairs(c)[i], orig = j === undefined ? null : c.original.steps[j];
    const cs = c.check && c.check.steps && c.check.steps[i];
    const names = Object.keys(c.draft.levels || {});
    const stated = (g, k) => has(own[g], k);
    const lvName = c.follow || (names.indexOf('level') >= 0 ? 'level' : names[0]);
    const lvPick = lvName ? (((c.draft.levels || {})[lvName] || {}).choices || []).find((x) => x.id === picksNow(c)[lvName]) : null;
    return {
      step: i, own, S: C.merged(c, i), levelWords: lvPick ? lvPick.label : '',
      tag(g, k) {
        const s = stated(g, k), v = s ? own[g][k] : undefined;
        if (s && isTok(v)) return { cls: 'tok', text: isLevelTok(v) ? 'The sequence’s level' : 'Worked out', title: isLevelTok(v) ? 'Played at the sequence’s measurement level' + (lvPick ? ', now ' + lvPick.label : '') + ': change the level and this follows' : 'Worked out when the step runs, from the project or a step before it' };
        const ws = !!orig && has((orig.settings || {})[g], k), was = ws ? orig.settings[g][k] : undefined;
        if (orig && (s || ws) && !same(v, was)) return { cls: 'run', text: 'Changed', title: 'Not as in “' + c.originalName + '”: ' + (ws ? 'there it was ' + show(was) : 'there the step didn’t set it'), unset: s ? unsetWords(base, m) : '' };
        if (s) return { cls: 'applied', text: 'Set here', title: base === 'defaults' ? 'The step sets it: not the app’s default' : 'The step sets it', unset: unsetWords(base, m) };
        if (g === 'noise' && k === 'grade' && limitSetsGrade(step)) return { cls: 'page', text: 'With its limit', title: 'The step has a limit of its own, so it grades the noise level, in dBV: not the page’s grade, unless the step or its preset sets this' };
        if (g === m && has(aloneOf(step), k)) return { cls: 'page', text: 'With its level', title: 'The step sets its own level, so it plays that level alone, flat and from the analyzer: not the page’s, unless the step sets it' };
        if (g === m && base === 'page') return { cls: 'page', text: 'The page’s', title: 'The step does not set this. When the step runs, it is used as set on ' + pageOf(m) + '. The current value is shown.' };
        return null;
      },
      token(g, k) {
        if (!stated(g, k) || !isTok(own[g][k])) return null;
        const v = own[g][k], w = cs && cs.tokens && cs.tokens[g] ? cs.tokens[g][k] : '';
        // the levels couldn't be bound (the check has no words at a level): the reason is the recipe's problem, in its words
        const unbound = !!c.check && !c.check.text, prob = c.check && (c.check.problem || (c.check.problems || [])[0]);
        const pv = cs && cs.preview && cs.preview[g] ? cs.preview[g][k] : null;
        const why = unbound ? (prob ? 'not worked out until the sequence’s problem is put right: ' + String(prob.message).replace(/[.\s]+$/, '') : 'not worked out until the sequence’s problem is put right')
          : cs && cs.why && cs.why[g] ? cs.why[g][k] : '';
        return { words: w || (isLevelTok(v) ? 'the measurement level, in ' + v.level : 'worked out when the step runs'), preview: typeof pv === 'number' ? pv : null, why: why || '' };
      },
      err(g, k) {
        const fe = c.fieldErr[i + ':' + g + '.' + k];
        if (fe) return fe;
        const p = c.check && (c.check.problems || []).find((x) => x.step === i && x.group === g && x.key === k);
        return p ? { text: sentence(p.message) } : null;
      },
      canFollow(g, k) {
        if (!names.length || g !== m || FOLLOW_NOT.indexOf(k) >= 0) return '';
        const f = sch(g)[k], sd = settingSide(g, k);
        if (!f || f.type !== 'number' || ['V', 'W', 'dBV'].indexOf(f.unit) < 0 || !sd) return '';
        const l = lvName && sideOf((c.draft.levels || {})[lvName]) === sd ? lvName : names.find((q) => sideOf(c.draft.levels[q]) === sd);
        return l ? f.unit : '';                                  // only beside a setting of a level's side
      },
      sideOf(g, k) { return settingSide(g, k); },
    };
  };

  // -- changing the draft ------------------------------------------------------------------------------------------------------
  const stepOf = (i) => { const c = cur(); return c ? c.draft.steps[+i] || null : null; };
  const tidy = (own, g) => { if (own[g] && !Object.keys(own[g]).length) delete own[g]; };
  // A value of the open step's measurement, from its panels: coerced as the app's schema has it. A step at the app's
  // defaults keeps only what differs from them; a step as the page stands states whatever is set (× leaves it again).
  C.write = (i, g, k, raw, el) => {
    const c = cur(), step = stepOf(i), f = sch(g)[k];
    if (!c || !step || !f) return;
    const key = i + ':' + g + '.' + k;
    const refuse = (text) => { c.fieldErr[key] = { text, typed: String(raw) }; QA.render(); };
    let v;
    if (f.type === 'bool') v = raw === true || raw === 'true' || raw === 'on';
    else if (f.type === 'enum') {
      v = (f.choices || []).find((x) => String(x) === String(raw));
      if (v === undefined) { refuse('“' + raw + '” isn’t one of its choices. Not changed.'); return; }
    } else if (f.type === 'number' && QA.ZERO_EMPTY && QA.ZERO_EMPTY.indexOf(g + '.' + k) >= 0 && String(raw).trim() === '') {
      v = 0;                                     // (a field 0 stands empty for: cleared, it is "not entered", as on the DAC page)
    } else if (f.type === 'number') {
      const add = el && el.dataset && el.dataset.add !== undefined ? parseFloat(el.dataset.add) : null;
      const unit = (el && el.dataset && el.dataset.unit) || f.unit || '';
      const x = add !== null ? QA.num(raw) + add : unit ? QA.parseTyped(raw, unit) : QA.num(raw);
      if (String(raw).trim() === '' || !isFinite(x)) { refuse('“' + raw + '” isn’t a value' + (unit ? ' in ' + unit : '') + ' (a number, or the way it is written: 1k, 100 mV). Not changed.'); return; }
      const lo = f.min, hi = f.max;
      if ((lo !== undefined && x < lo) || (hi !== undefined && x > hi)) { refuse((lo !== undefined && hi !== undefined ? 'From ' + lo + ' to ' + hi : lo !== undefined ? 'At least ' + lo : 'At most ' + hi) + (f.unit ? ' ' + f.unit : '') + '. Not changed.'); return; }
      v = x;
    } else v = String(raw);
    delete c.fieldErr[key];
    const own = step.settings || (step.settings = {}), grp = own[g] || (own[g] = {}), pre = presetOf(step);
    if ((step.base || 'page') === 'defaults' && g === step.meas && same(v, f.default) && !(pre && has(pre.settings, k))) delete grp[k]; else grp[k] = v;
    tidy(own, g);
    C.changed();
  };
  // A field of the step itself: its name, measurement, load, what it asks and notes down, its limit, its base
  C.stepField = (i, k, raw) => {
    const c = cur(), st = stepOf(i);
    if (!c || !st) return;
    const key = i + ':' + k, txt = String(raw);
    if (k === 'seconds') {
      const x = QA.num(txt);
      if (!isFinite(x) || x < 5 || x > 3600) { c.fieldErr[key] = { text: '“' + txt + '” isn’t a length from 5 to 3600 seconds. Not changed.', typed: txt }; QA.render(); return; }
      delete c.fieldErr[key];
      st.seconds = x;
    } else if (k === 'load' || k === 'limit') {
      const x = txt.trim() === '' ? null : k === 'load' ? QA.parseTyped(txt, 'Ω') : QA.num(txt);
      if (x !== null && (!isFinite(x) || (k === 'load' && !(x > 0)))) {
        c.fieldErr[key] = { text: k === 'load' ? '“' + txt + '” isn’t a resistance (100, 4k7, 1 MΩ). Not changed.' : '“' + txt + '” isn’t a number. Not changed.', typed: txt };
        QA.render();
        return;
      }
      delete c.fieldErr[key];
      st[k] = x;
      if (k === 'load') C.sayChoices(c);                                   // the choices' words name the load their steps run into
    } else if (k === 'graded') st.limit = raw === 'no' ? false : null;
    else if (k === 'meas') {
      if (raw === st.meas || QA.MEAS.indexOf(raw) < 0) return;
      if (st.settings) delete st.settings[st.meas];
      st.meas = raw;
      st.preset = '';
      if (!sch('limits')[raw] || st.limit !== false) st.limit = null;
      Object.keys(c.fieldErr).forEach((x) => { if (x.indexOf(i + ':') === 0) delete c.fieldErr[x]; });
    } else if (k === 'base') { if (raw === 'defaults') st.base = 'defaults'; else delete st.base; } else if (k === 'onFail') st.onFail = raw === 'stop' ? 'stop' : 'continue';
    else if (k === 'askAfterPrevious') { if (raw === 'yes') st.askAfterPrevious = true; else delete st.askAfterPrevious; }
    else if (k === 'usesPrevious') { if (raw === 'yes') st.usesPrevious = true; else delete st.usesPrevious; }
    else if (k === 'bench') { if (raw === 'swap' || raw === 'swapBack') st.bench = raw; else delete st.bench; }
    else if (k === 'series') { if (raw === 'first' || raw === 'last') st.series = raw; else delete st.series; }
    else if (k === 'preset' || k === 'name' || k === 'ask' || k === 'note') {
      // an instruction is kept as typed while it is typed (a line just begun, a space before the next word: a redraw
      // never takes them away); its lines are trimmed, and empty ones dropped, as the draft goes to the app (C.body).
      // Cleared, the bench change drawn with it goes too
      if (st[k] === txt) return;
      st[k] = txt;
      if (k === 'ask' && !txt.trim()) delete st.bench;
    }
    else return;
    C.changed();
  };
  // A field of the recipe: its name, about, needs, what it runs with; and the creator's own choices
  C.field = (k, raw, el) => {
    const c = cur();
    if (!c) return;
    if (k === 'copyFrom') { C.copyFrom(raw); return; }
    if (k === 'addMeas') { c.addMeas = raw; QA.render(); return; }
    if (k === 'follow') { c.follow = raw; QA.render(); return; }
    if (k === 'pick') { c.picks[el.dataset.l] = raw; c.rev += 1; schedule(c, 0); QA.render(); return; }       // the preview only: the draft is as it was
    if (k === 'dut') c.draft.session = raw === 'device' || raw === 'none' ? { dut: raw } : {};
    else if (k === 'name' || k === 'about' || k === 'needs' || k === 'before') { if (c.draft[k] === String(raw)) return; c.draft[k] = String(raw); if (k === 'name') c.nameTyped = true; } else return;
    C.changed();
  };
  C.levelField = (l, k, raw) => {
    const c = cur(), L = c && c.draft.levels && c.draft.levels[l];
    if (!L) return;
    if (k === 'label') L.label = String(raw);
    else if (k === 'custom') { if (LEVEL_UNITS.indexOf(raw) >= 0) L.custom = raw; else delete L.custom; }
    else if (k === 'every') { if (raw === 'yes') c.draft.every = l; else if (c.draft.every === l) delete c.draft.every; }
    else if (k === 'side') {
      if (raw !== 'output' && raw !== 'input') return;
      // a power typed in watts can be put into volts; an entry from the rating or held the same as another level can't,
      // and is set aside below instead
      if (raw === 'input' && ((L.choices || []).some((ch) => { const u = unitOf(ch); return !outputOnly(ch, c.draft.levels) && (u === 'W' || u === 'mW' || ch.keep === 'W'); }) || L.custom === 'W' || L.custom === 'mW')) {
        QA.toast('An input level is a voltage: put the entries in watts into volts first (or take them out), then make it the input level.', 9000);
        QA.render();
        return;
      }
      if (raw === 'input' && (L.choices || []).length && L.choices.every((ch) => outputOnly(ch, c.draft.levels))) {
        QA.toast('Every entry of “' + L.label + '” is taken from the rated output, or held the same as an output level or at another level’s power, and an input level is what the generator plays: add an entry in volts first, then make it the input level.', 9000);
        QA.render();
        return;
      }
      L.side = raw;
      (c.draft.steps || []).forEach((st, i) => C.rebind(c, i, l));     // every step bound to it follows to the other side's setting
      const moved = sortAside(c);                                       // the entries an input level can't take: set aside, or back
      if (moved) QA.toast(moved, 10000);
    } else return;
    C.changed();
  };
  // The setting a level binds in a measurement, by side and unit kind: the device's output in volts (outV) or watts
  // (outW), or the generator's level (level); null where the measurement has no such setting.
  const bindKey = (m, side, unit) => {
    const keys = sch(m) || {};
    if (side === 'input') return keys.level && settingSide(m, 'level') === 'input' ? 'level' : null;
    const k = unit === 'W' || unit === 'mW' ? 'outW' : 'outV';
    return keys[k] ? k : null;
  };
  const driveFor = (side, unit) => (side === 'input' ? 'Generator' : unit === 'W' || unit === 'mW' ? 'Output watts' : 'Output volts');
  const levelUnitKind = (lv) => { const d = (lv.choices || []).find((ch) => ch.id === lv.default) || (lv.choices || [])[0]; const u = d ? unitOf(d) : null; return u === 'W' || u === 'mW' ? 'W' : u === 'dBV' ? 'dBV' : 'V'; };
  // A step's binding to level l put on the setting that matches the level's side (after the side changed): the old
  // binding of that level in the step is taken away, the new one set, the drive set to match.
  C.rebind = (c, i, l) => {
    const st = c.draft.steps[i], L = c.draft.levels[l];
    if (!st || !L) return;
    const own = st.settings || (st.settings = {}), g = st.meas, kv = own[g] || {};
    let was = null;
    Object.keys(kv).forEach((k) => { const v = kv[k]; if (isLevelTok(v) && (v.param || 'level') === l) { was = { k, t: v }; delete kv[k]; } });
    if (!was) return;
    const kind = levelUnitKind(L), key = bindKey(g, sideOf(L), kind);
    if (!key) { tidy(own, g); return; }
    const unit = sideOf(L) === 'input' ? 'dBV' : kind === 'W' ? 'W' : 'V';
    const t = { level: unit };
    if (l !== 'level') t.param = l;
    if (was.t.dB) t.dB = was.t.dB;
    (own[g] = own[g] || {})[key] = t;
    if (sch(g).drive) own[g].drive = driveFor(sideOf(L), unit);
  };
  const unitOf = (ch) => LEVEL_UNITS.find((u) => has(ch, STATED[u])) || null;
  C.choiceField = (l, j, k, raw) => {
    const c = cur(), L = c && c.draft.levels && c.draft.levels[l], ch = L && L.choices[+j];
    if (!ch) return;
    if (k === 'default') { L.default = ch.id; c.picks[l] = ch.id; }             // the preview follows the entry the pulldown starts on
    else if (k === 'label') { ch.label = String(raw); ch.short = ruleShort(raw); }           // a choice worked out from the project: its words are typed
    else if (k === 'value' || k === 'unit') {
      const u0 = unitOf(ch);
      if (!u0) return;                                             // a level from the rated output, or the same as another: not typed here
      const x0 = +ch[STATED[u0]], u = k === 'unit' ? raw : u0, x = k === 'value' ? QA.num(raw) : x0;
      if (LEVEL_UNITS.indexOf(u) < 0) return;
      if (!isFinite(x)) { c.fieldErr['lv:' + l + ':' + j] = { text: '“' + raw + '” isn’t a number. Not changed.', typed: String(raw) }; QA.render(); return; }
      delete c.fieldErr['lv:' + l + ':' + j];
      C.sayChoice(c, l, ch, x, u);
    } else return;
    C.changed();
  };
  // The tool's words for a choice with a level typed: kept in the file as label and short, and the level in the unit it reads
  // best in. Every choice's words follow their level again when the steps' loads change.
  C.sayChoice = (c, l, ch, x, u) => {
    const w = levelWords(c.draft, l, x, u);
    LEVEL_UNITS.forEach((uu) => { delete ch[STATED[uu]]; });
    ch[STATED[w.u]] = w.x;
    ch.label = w.label;
    ch.short = w.short;
  };
  C.sayChoices = (c) => {
    const L = c.draft.levels || {};
    Object.keys(L).forEach((l) => (L[l].choices || []).forEach((ch) => { const u = unitOf(ch); if (u) C.sayChoice(c, l, ch, +ch[STATED[u]], u); }));
  };
  C.levelAdd = () => {
    const c = cur();
    if (!c) return;
    const L = c.draft.levels || (c.draft.levels = {});
    if (Object.keys(L).length >= 4) { QA.toast('A sequence has four levels at most.'); return; }
    let n = 'level', x = 2;
    while (L[n]) { n = 'level' + x; x += 1; }
    // the names: one level is Measurement level; a second makes them Measurement level 1 and 2, a third is 3, and so on
    // (a name typed over by hand is left as typed)
    const names = Object.keys(L);
    if (names.length === 1 && L[names[0]].label === 'Measurement level') L[names[0]].label = 'Measurement level 1';
    L[n] = { label: names.length ? 'Measurement level ' + (names.length + 1) : 'Measurement level', default: '1v', side: 'output', choices: [{ id: '1v', label: '1 V', short: '1 V', volts: 1 }] };     // no Your own entry: custom is left out
    c.picks[n] = '1v';
    if (!names.length) (c.draft.steps || []).forEach((st, i) => C.bindDefault(c, i));      // the first level: the steps take it as their default
    C.changed();
  };
  // What a value worked out at run time becomes as a plain value: what it works out to now (the app's preview, at the level
  // shown), or, when that can't be worked out as the project stands, the value the step has without it. The second is
  // returned in words, so the caller can say so instead of putting a default in silently.
  const plainOf = (c, i, g, k) => {
    const p = C.checked() ? preview(c, i, g, k) : undefined;
    if (typeof p === 'number' && isFinite(p)) return { v: p, missed: '' };
    const st = c.draft.steps[i], f = sch(g)[k], S = C.merged(c, i), pre = presetOf(st);
    const v = S[g] && S[g][k] !== undefined && !isTok(S[g][k]) ? clone(S[g][k]) : f ? clone(f.default) : 0;
    const from = pre && g === st.meas && has(pre.settings, k) ? 'as the preset “' + pre.name + '” has it'
      : (st.base || 'page') === 'defaults' || g !== st.meas ? 'the app’s default' : 'the value set on ' + pageOf(st.meas);
    return { v, missed: 'Step ' + (i + 1) + ', ' + ((f && f.label) || k) + ', couldn’t be worked out as the project stands: it is now ' + show(v) + (f && f.unit ? ' ' + f.unit : '') + ', ' + from };
  };
  // Where a value that follows level l sits inside another value worked out at run time (phono's S/N reference from the
  // gain): such a value can't be made plain piece by piece, so the level isn't taken away under it.
  const inside = (v, l) => isTok(v) && Object.keys(v).some((x) => { const w = v[x]; return isTok(w) && ((isLevelTok(w) && (w.param || 'level') === l) || inside(w, l)); });
  // A level taken away: each value that followed it keeps what it gives at the level shown, as a plain value, and {name}
  // in the about, the needs and the steps' names and asks becomes that choice's words as the app gives them (the check's
  // levelText, else the choice's own words). A value that can't be worked out now is said in a toast.
  C.levelDel = (l) => {
    const c = cur(), L = c && c.draft.levels;
    if (!L || !L[l]) return null;
    const other = Object.keys(L).find((n) => n !== l && (L[n].choices || []).some((ch) => has(ch, 'same') && ch.same === l));
    if (other) { QA.toast('“' + (L[other].label || other) + '” has an entry that is the same voltage or power as this level: take that level away first.', 8000); return null; }
    let deep = null;
    c.draft.steps.forEach((st, i) => { Object.keys(st.settings || {}).forEach((g) => { Object.keys(st.settings[g] || {}).forEach((k) => { if (!deep && inside(st.settings[g][k], l)) deep = { i, g, k }; }); }); });
    if (deep) {
      QA.toast('Step ' + (deep.i + 1) + ', ' + ((sch(deep.g)[deep.k] || {}).label || deep.k) + ', is worked out when it runs from a value that follows this level: make it a plain value first (Make it a plain value), then take the level away.', 9000);
      return null;
    }
    return withAnswer(c, () => {
      const LL = c.draft.levels;
      if (!LL || !LL[l]) return;
      const pick = picksNow(c)[l], ch = (LL[l].choices || []).find((x) => x.id === pick) || {};
      const said = C.checked() && c.check.levelText && typeof c.check.levelText[l] === 'string' ? c.check.levelText[l] : '';
      const words = said || ch.short || ch.label || '';
      const missed = [];
      c.draft.steps.forEach((st, i) => {
        Object.keys(st.settings || {}).forEach((g) => {
          Object.keys(st.settings[g] || {}).forEach((k) => {
            const v = st.settings[g][k];
            if (!isLevelTok(v) || (v.param || 'level') !== l) return;
            const x = plainOf(c, i, g, k);
            st.settings[g][k] = x.v;
            if (x.missed) missed.push(x.missed);
          });
        });
      });
      const put = (o, k) => { if (typeof o[k] === 'string') o[k] = o[k].split('{' + l + '}').join(words); };
      put(c.draft, 'about');
      put(c.draft, 'needs');
      put(c.draft, 'before');
      c.draft.steps.forEach((st) => { put(st, 'name'); put(st, 'ask'); });
      delete LL[l];
      delete c.picks[l];
      if (c.aside) delete c.aside[l];
      if (c.follow === l) c.follow = '';
      if (!Object.keys(LL).length) delete c.draft.levels;
      C.changed();
      if (missed.length) QA.toast(missed.join('. ') + '.', 12000);
    });
  };
  C.choiceAdd = (l) => {
    const c = cur(), L = c && c.draft.levels && c.draft.levels[l];
    if (!L) return;
    const aside = (((c.aside || {})[l] || {}).list || []);          // set aside while it is the input: they come back, and count
    if (L.choices.length + aside.length >= 12) { QA.toast('A level has twelve entries at most' + (aside.length ? ', the ' + aside.length + ' set aside while it is the input among them' : '') + '.'); return; }
    const ids = L.choices.map((x) => x.id).concat(aside.map((x) => x.ch.id));
    let n = L.choices.length + 1;
    while (ids.indexOf('c' + n) >= 0) n += 1;
    const u = L.custom || L.choices.map(unitOf).find(Boolean) || 'V', ch = { id: 'c' + n, label: '', short: '' };
    ch[STATED[u]] = 1;
    C.sayChoice(c, l, ch, 1, u);
    L.choices.push(ch);
    C.changed();
  };
  C.choiceDel = (l, j) => {
    const c = cur(), L = c && c.draft.levels && c.draft.levels[l];
    if (!L || !L.choices[+j]) return;
    if (L.choices.length < 2) { QA.toast('A level keeps one entry at least: take the level away instead.'); return; }
    const gone = L.choices.splice(+j, 1)[0];
    if (L.default === gone.id) L.default = L.choices[0].id;
    if (c.picks[l] === gone.id) delete c.picks[l];
    C.changed();
  };
  C.stepAdd = () => {
    const c = cur();
    if (!c) return;
    if (c.draft.steps.length >= MAX_STEPS) { QA.toast('A sequence holds ' + MAX_STEPS + ' steps at most.'); return; }
    c.draft.steps.push(C.blankStep(c.addMeas));
    c.open = c.draft.steps.length - 1;
    C.bindDefault(c, c.open);
    C.changed();
  };
  // A step's level setting bound to the recipe's level, as the default a new step starts with (the level's side says
  // which setting); a step that already sets that setting, or follows a level, is left as it is.
  C.bindDefault = (c, i) => {
    const names = Object.keys(c.draft.levels || {});
    if (!names.length) return;
    const l = c.follow && names.indexOf(c.follow) >= 0 ? c.follow : names.indexOf('level') >= 0 ? 'level' : names[0];
    const st = c.draft.steps[i], L = c.draft.levels[l], g = st.meas;
    const kind = levelUnitKind(L), key = bindKey(g, sideOf(L), kind);
    if (!key) return;
    const own = st.settings || (st.settings = {}), kv = own[g] || {};
    if (Object.keys(kv).some((k) => isLevelTok(kv[k])) || has(kv, key)) return;
    const unit = sideOf(L) === 'input' ? 'dBV' : kind === 'W' ? 'W' : 'V';
    const t = { level: unit };
    if (l !== 'level') t.param = l;
    (own[g] = own[g] || {})[key] = t;
    if (sch(g).drive && !has(kv, 'drive')) own[g].drive = driveFor(sideOf(L), unit);
  };
  C.stepDel = (i) => {
    const c = cur(), s = c && c.draft.steps;
    if (!s || s.length < 2 || !s[+i]) return;
    s.splice(+i, 1);
    c.open = Math.max(0, Math.min(c.open > +i ? c.open - 1 : c.open, s.length - 1));
    c.fieldErr = {};
    C.changed();
  };
  C.stepDup = (i) => {
    const c = cur(), s = c && c.draft.steps;
    if (!s || !s[+i]) return;
    if (s.length >= MAX_STEPS) { QA.toast('A sequence holds ' + MAX_STEPS + ' steps at most.'); return; }
    s.splice(+i + 1, 0, clone(s[+i]));
    c.open = +i + 1;
    c.fieldErr = {};
    C.changed();
  };
  C.stepMove = (i, d) => {
    const c = cur(), s = c && c.draft.steps, a = +i, b = a + (+d);
    if (!s || b < 0 || b >= s.length) return;
    const x = s[a];
    s[a] = s[b];
    s[b] = x;
    c.open = b;
    c.fieldErr = {};
    C.changed();
  };
  C.stepOpen = (i) => { const c = cur(); if (c && c.draft.steps[+i]) { c.open = +i; QA.render(); } };
  // Back to defaults: the step's own values of its measurement go, and what it doesn't set is the app's defaults (the
  // values that follow the level, or are worked out at run time, stay)
  C.stepDefaults = (i) => {
    const st = stepOf(i);
    if (!st) return;
    const own = st.settings || (st.settings = {}), grp = own[st.meas] || {};
    Object.keys(grp).forEach((k) => { if (!isTok(grp[k])) delete grp[k]; });
    tidy(own, st.meas);
    st.base = 'defaults';
    st.preset = '';
    C.changed();
  };
  // Take the page's settings: the step states the measurement's run and analysis settings as its page stands now
  C.takePage = (i) => {
    const st = stepOf(i);
    if (!st || !QA.S.server.project) return;
    const m = st.meas, f = sch(m), now = QA.S.server.settings[m] || {}, own = st.settings || (st.settings = {}), grp = own[m] || {}, keep = {};
    let n = 0, held = 0;
    Object.keys(now).forEach((k) => {
      if (!f[k] || (f[k].kind !== 'run' && f[k].kind !== 'analysis')) return;
      // the Generator's file is taken only while the page plays it: one chosen once and left behind stays off the step
      if (m === 'gen' && k === 'file' && now.signal !== 'File') return;
      if (isTok(grp[k])) { keep[k] = grp[k]; held += 1; return; }
      if ((st.base || 'page') === 'defaults' && same(now[k], f[k].default)) return;
      keep[k] = clone(now[k]);
      n += 1;
    });
    if (Object.keys(keep).length) own[m] = keep; else delete own[m];
    st.preset = '';
    QA.toast('Step ' + (+i + 1) + ' now sets ' + n + ' setting' + (n === 1 ? '' : 's') + ', copied from ' + pageOf(m)
      + (held === 1 ? '; the one that follows the level or is worked out stays as it was' : held ? '; the ' + held + ' that follow the level or are worked out stay as they were' : '') + '.', 6000);
    C.changed();
  };
  C.unset = (i, g, k) => {
    const st = stepOf(i);
    if (!st || !has((st.settings || {})[g], k)) return;
    delete st.settings[g][k];
    tidy(st.settings, g);
    C.changed();
  };
  C.follow = (i, g, k, unit) => {
    const c = cur(), st = stepOf(i), names = Object.keys((c && c.draft.levels) || {});
    if (!st || !names.length || ['V', 'W', 'dBV'].indexOf(unit) < 0) return;
    const sd = settingSide(g, k);
    const p0 = c.follow && names.indexOf(c.follow) >= 0 ? c.follow : names.indexOf('level') >= 0 ? 'level' : names[0];
    const p = sd && sideOf(c.draft.levels[p0]) === sd ? p0 : names.find((q) => sideOf(c.draft.levels[q]) === sd);
    if (!p) { QA.toast('The sequence’s level is the device’s ' + sideOf(c.draft.levels[p0]) + ' level: it sets a setting of that side, not this one.', 8000); return; }
    const t = { level: unit };
    if (p !== 'level') t.param = p;
    const own = st.settings || (st.settings = {});
    (own[g] = own[g] || {})[k] = t;
    if (sch(g).drive) own[g].drive = driveFor(sd, unit);           // the step plays by the level's side: generator, volts out or watts out
    C.changed();
  };
  // Make it a plain value: the number it works out to now in its place, or, when it can't be worked out as the project
  // stands, the value the step has without it, said in a toast
  C.plain = (i, g, k) => {
    const c = cur(), st = stepOf(i);
    if (!c || !st || !has((st.settings || {})[g], k)) return null;
    return withAnswer(c, () => {
      if (stepOf(i) !== st || !has((st.settings || {})[g], k)) return;
      const x = plainOf(c, +i, g, k);
      st.settings[g][k] = x.v;
      C.changed();
      if (x.missed) QA.toast(x.missed + '.', 9000);
    });
  };
  C.summary = (v) => { const c = cur(); if (c) { c.summary = v === 'original' ? 'original' : 'defaults'; QA.render(); } };

  // -- saving, and when the name is taken ----------------------------------------------------------------------------------------
  const focus = (sel, select) => setTimeout(() => { const el = document.querySelector(sel); if (el) { el.focus(); if (select && el.select) el.select(); } }, 120);
  const saved = (c, r, edit) => {
    if (cur() === c) { clearTimeout(checkT); QA.S.ui.creator = null; }
    const file = r.file || r.id + '.json';
    QA.toast(edit ? 'Saved “' + r.name + '” (' + file + ').' : 'Saved “' + r.name + '” as ' + file + ' in the sequence folder.', 7000);
    if (c.origin === 'welcome' && QA.S.server && !QA.S.server.project) Object.assign(QA.S.ui, { wHow: 'sequence', wSeq: 'existing', wKind: r.id }) && QA.newWiring();      // chosen in step 2 of the form (a wiring answered for another kind of device goes)
    QA.S.ui.recipeFocus = r.id;
    C.last = r;
    QA.render();
    return r;
  };
  const post = async (c, how) => {
    try { return saved(c, await QA.post('/api/v1/recipes', Object.assign(C.body(c), { ifExists: how })), false); } catch (e) {
      const x = e.detail || {};
      if (e.code === 'recipe_exists') c.ask = { kind: 'exists', id: x.id, name: x.name, file: x.file, by: x.by, error: x.error };
      else if (e.code === 'builtin_recipe') c.ask = { kind: 'builtin' };
      else c.err = (e && e.message) || String(e);
      QA.render();
      return null;
    }
  };
  C.save = async (asNew) => {
    const c = cur();
    if (!c) return null;
    if (!String(c.draft.name || '').trim()) { QA.toast('Give the sequence a name first.'); focus('#crName'); return null; }
    c.err = null;
    c.ask = null;
    if (c.mode !== 'edit' || asNew) return post(c, 'refuse');
    try { return saved(c, await QA.put('/api/v1/recipes/' + c.id, C.body(c)), true); } catch (e) {
      if (e.code === 'builtin_recipe') c.ask = { kind: 'builtin' }; else c.err = (e && e.message) || String(e);
      QA.render();
      return null;
    }
  };
  C.overwrite = () => { const c = cur(); return c ? post(c, 'replace') : null; };
  C.rename = () => { const c = cur(); if (!c) return; c.ask = null; QA.render(); focus('#crName', true); };
  // Import a recipe file: saved as yours, or, if its name is taken, opened in the creator with the same question
  C.importFile = async (path) => {
    try {
      const r = await QA.post('/api/v1/recipes/import', { path, ifExists: 'refuse' });
      QA.toast('Imported “' + r.name + '” (' + (r.file || r.id + '.json') + ').', 7000);
      return { saved: r };
    } catch (e) {
      const x = e.detail || {};
      if ((e.code === 'recipe_exists' || e.code === 'builtin_recipe') && x.recipe) {
        C.openImport(x.recipe, e.code === 'builtin_recipe' ? { kind: 'builtin' } : { kind: 'exists', id: x.id, name: x.name, file: x.file, by: x.by, error: x.error }, String(path).split('/').pop());
        return { asked: e.code };
      }
      QA.fail(e);
      return { error: (e && e.message) || String(e) };
    }
  };
  C.exportTo = async (id, path) => {
    const r = await QA.post('/api/v1/recipes/' + id + '/export', { path });
    QA.toast('Saved ' + String(r.path).split('/').pop() + '.', 8000);
    return r;
  };
  QA.importRecipe = C.importFile;
  QA.exportRecipe = C.exportTo;

  // -- drawing ---------------------------------------------------------------------------------------------------------------------
  const opt = (v, label, on, extra) => `<option value="${esc(v)}"${on ? ' selected' : ''}${extra || ''}>${esc(label)}</option>`;
  const recipeOpts = (sel) => {
    const G = QA.recipeGroups();
    return (G.canned.length ? `<optgroup label="Built in">${G.canned.map((r) => opt(r.id, r.name, r.id === sel)).join('')}</optgroup>` : '')
      + (G.own.length ? `<optgroup label="Yours">${G.own.map((r) => opt(r.id, r.name, r.id === sel)).join('')}</optgroup>` : '');
  };
  const choiceWords = (ch, levels) => {
    if (has(ch, 'rated')) return (ch.rated ? (ch.rated > 0 ? '+' : '−') + Math.abs(ch.rated) + ' dB from' : 'At') + ' the rated output (Project page)' + (ch.else ? ', ' + LEVEL_UNITS.filter((u) => has(ch.else, STATED[u])).map((u) => lvFmt(ch.else[STATED[u]], u)).join(' or ') + ' when none is given' : '');
    if (has(ch, 'same')) return 'The same ' + (ch.keep === 'W' ? 'power' : 'voltage') + ' as ' + ((levels[ch.same] || {}).label || ch.same) + ' gives into ' + QA.ohms(ch.at);
    return '';
  };
  // What {level} reads as at an entry, as the app words it: its short words; for one held the same as another level, what
  // it comes to (the first figure of the check's worked words) and its rule, "1 mW (same power as 330 Ω)", where the other
  // level's pick needs nothing of the project (a level typed in, or a value of one's own), else its short words alone
  const nameWords = (ch, w, levels, picks) => {
    if (!has(ch, 'same')) return ch.short || ruleShort(ch.label);
    const rule = 'same ' + (ch.keep === 'W' ? 'power' : 'V') + ' as ' + QA.ohms(+ch.at), o = levels[ch.same] || {}, op = picks[ch.same];
    const free = typeof op === 'number' || !!unitOf((o.choices || []).find((x) => x.id === op));
    return free && w && !/^needs/.test(w) ? String(w).replace(/\s*\(.*\)$/, '') + ' (' + rule + ')' : ch.short || rule;
  };
  // An input level takes only levels typed in volts: entries from the rated output, or the same as an output level, are
  // not offered (set aside while it is the input, said here), and the hint says how to have them (R7)
  const sideRow = (n, lv, c) => {
    const aside = ((((c && c.aside) || {})[n] || {}).list || []).map((x) => '“' + x.ch.label + '”');
    return `<label class="cr-f"><span>This level is</span><select data-cl="side" data-l="${esc(n)}" aria-label="Which side of the device the level is">${opt('output', 'The device’s output', sideOf(lv) === 'output')}${opt('input', 'The device’s input', sideOf(lv) === 'input')}</select>`
      + `<small class="cr-hint">${sideOf(lv) === 'output' ? 'Volts or watts out of the device, into its load: a quiet probe reads the device’s gain first, and the generator is set so the output comes to this level, never above the ceiling. Volts, dBV, watts or milliwatts.' : 'What the generator plays into the device: it is set to this level and the device gets it at its input. Volts, millivolts or dBV: a power can’t be set at an input. Set This level is to the device’s output to use a level from its rating.' + (aside.length ? ' Set aside while it is the input, and back when it is the output again: ' + esc(aside.join(', ')) + '.' : '')}</small></label>`;
  };
  const levelsHtml = (c) => {
    // The measurement level: what every step marked Follow the level plays at. One level is the whole section; a recipe
    // that offers a choice of levels on its card (the built-in amplifier recipes do) shows the menu that choice is made of,
    // and any recipe can open it from a link.
    const L = c.draft.levels || {}, names = Object.keys(L), picks = picksNow(c);
    // what the entries worked out from the project come to as it stands (the check's worked: "3.33 W", "needs the load")
    const worked = (C.checked() && c.check.worked) || {};
    const entryBox = (n, ch, j) => {
      const u = unitOf(ch), fe = c.fieldErr['lv:' + n + ':' + j];
      return (u ? `<span class="field cr-val${fe ? ' bad' : ''}"><input class="num" data-cc="value" data-l="${esc(n)}" data-j="${j}" value="${esc(fe ? fe.typed : String(ch[STATED[u]]))}" aria-label="The level" spellcheck="false"></span>`
        + `<select data-cc="unit" data-l="${esc(n)}" data-j="${j}" aria-label="Its unit">${unitsFor(L[n]).map((x) => opt(x, x, x === u)).join('')}</select>`
        : `<span class="field"><input data-cc="label" data-l="${esc(n)}" data-j="${j}" value="${esc(ch.label)}" placeholder="What the card calls it" aria-label="What the card calls the level" spellcheck="false"></span>`)
        + (fe ? `<div class="hint bad cr-sub">${esc(fe.text)}</div>` : '');
    };
    const blocks = names.map((n) => {
      const lv = L[n], entries = lv.choices || [];
      const menu = entries.length > 1 || !!lv.custom || !!c.menuOpen[n];
      if (!menu) {
        // one level: a value and its unit, nothing else
        const ch = entries[0], u = unitOf(ch);
        const nameRow = names.length > 1 ? `<div class="cr-row"><span class="cr-pid num" title="In a step’s name or instruction, {${esc(n)}} reads as this level">{${esc(n)}}</span><span class="field grow"><input data-cl="label" data-l="${esc(n)}" value="${esc(lv.label)}" placeholder="The level’s name" aria-label="The level’s name" spellcheck="false"></span></div>` : '';
        return `<div class="cr-level">${nameRow}${sideRow(n, lv, c)}<label class="cr-f"><span>${names.length > 1 ? 'Its level' : esc(lv.label)}</span><span class="cr-cfv">${entryBox(n, ch, 0)}</span>`
          + `<small class="cr-hint">Every step whose level setting is tagged The sequence’s level plays at it${u ? '; the card and the steps’ names say “' + esc(ch.label) + '”' : ': ' + esc(choiceWords(ch, L)) + ((worked[n] || {})[ch.id] ? ': ' + esc(/^needs/.test(worked[n][ch.id]) ? worked[n][ch.id] : worked[n][ch.id] + ' on this project') : '')}.</small></label>`
          + `<div class="cr-row"><button type="button" class="linkish" data-act="creator-level-menu" data-l="${esc(n)}" title="Let the person running the sequence choose the level from a pulldown of entries on its card">Offer a pulldown of levels on the card</button>`
          + `<button type="button" class="cr-x" data-act="creator-level-del" data-l="${esc(n)}" title="Take the level away: each value that follows it keeps what it is, as a plain value" aria-label="Take the level ${esc(lv.label)} away">×</button></div></div>`;
      }
      const rows = entries.map((ch, j) => {
        const u = unitOf(ch), w = ((worked[n] || {})[ch.id]);
        const words = (u ? 'Listed as “' + ch.label + '”' : choiceWords(ch, L) + (w ? ': ' + (/^needs/.test(w) ? w : w + ' on this project') : '')) + '; a step’s name then reads “at ' + nameWords(ch, w, L, picks) + '”.';
        return `<div class="cr-choice"><input type="radio" name="crdef-${esc(n)}" data-cc="default" data-l="${esc(n)}" data-j="${j}" ${lv.default === ch.id ? 'checked' : ''} aria-label="The pulldown starts on: ${esc(ch.label)}" title="The pulldown starts on this entry">`
          + `<div class="cr-cfs"><label class="cr-cf${u ? '' : ' wide'}"><span>${u ? 'The level' : 'Worked out when it runs'}</span><span class="cr-cfv">${entryBox(n, ch, j)}</span></label><small class="cr-hint cr-cf-words">${esc(words)}</small></div>`
          + `<button type="button" class="cr-x" data-act="creator-choice-del" data-l="${esc(n)}" data-j="${j}" ${entries.length > 1 ? '' : 'disabled'} title="Take this entry out of the pulldown" aria-label="Take the entry ${esc(ch.label)} out">×</button></div>`;
      }).join('');
      const preview = `<label class="cr-f cr-preview"><span>On the card</span><span class="cr-card"><span class="muted">${esc(lv.label)}</span><select disabled aria-label="The pulldown as the card shows it">${entries.map((ch) => opt(ch.id, QA.entryLabel('', n, ch, worked), ch.id === lv.default)).join('')}${lv.custom ? opt('*own', 'Your own', false) : ''}</select></span></label>`;
      return `<div class="cr-level"><p class="cr-hint">This sequence offers a pulldown of levels: the person running it chooses an entry from it on its card, and every step whose level setting is tagged The sequence’s level plays at the entry chosen.</p>`
        + `<div class="cr-row"><span class="cr-pid num" title="In a step’s name or instruction, {${esc(n)}} reads as the entry chosen">{${esc(n)}}</span><span class="field grow"><input data-cl="label" data-l="${esc(n)}" value="${esc(lv.label)}" placeholder="The pulldown’s name on the card" aria-label="The pulldown’s name on the card" spellcheck="false"></span>`
        + `<button type="button" class="cr-x" data-act="creator-level-del" data-l="${esc(n)}" title="Take the level away: each value that follows it keeps what it is at the entry shown, as a plain value, and {${esc(n)}} reads as that entry’s words" aria-label="Take the level ${esc(lv.label)} away">×</button></div>`
        + sideRow(n, lv, c)
        + preview
        + `<div class="cr-ch"><b>What the pulldown lists</b><span class="cr-hint">Each entry is one level; the dot marks the one the pulldown starts on.</span></div>`
        + `<div class="cr-choices">${rows}</div>`
        + `<div class="cr-row"><button type="button" class="tool" data-act="creator-choice-add" data-l="${esc(n)}" title="One more entry in the pulldown">Add an entry</button></div>`
        + (entries.length > 1 ? `<label class="cr-f"><span>${esc(QA.everyWords(lv.label, entries.length))}</span><select data-cl="every" data-l="${esc(n)}" aria-label="${esc(QA.everyWords(lv.label, entries.length))}: whether the card starts with it ticked">${opt('no', 'No: one level, the entry chosen on the card', c.draft.every !== n)}${opt('yes', 'Yes: each entry in turn', c.draft.every === n)}</select><small class="cr-hint">No: the entry chosen from the card’s pulldown is the one level a run plays at. Yes: the card starts with ${esc(QA.everyWords(lv.label, entries.length))} ticked, and the sequence runs once at each entry above, from the lowest level to the highest, as one job, each round saved as a run of its own; steps that don’t follow the level run once. Two entries that come to the same level on a project are one round there, and the card counts them once. Unticked on the card, it stays unticked in that project until it is ticked again.</small></label>` : '')
        + `<label class="cr-f"><span>Also a “Your own” entry, where any level is typed when it is chosen</span><select data-cl="custom" data-l="${esc(n)}" aria-label="Whether the pulldown ends with Your own, and the unit a level is typed in">${opt('', 'No', !lv.custom)}${unitsFor(lv).map((x) => opt(x, 'Yes, typed in ' + x, lv.custom === x)).join('')}</select></label>`
        + `<label class="cr-f"><span>Preview the steps at the entry</span><select data-creator="pick" data-l="${esc(n)}" aria-label="Preview the steps at an entry of ${esc(lv.label)}">${entries.map((ch) => opt(ch.id, QA.entryLabel('', n, ch, worked), picks[n] === ch.id)).join('')}</select><small class="cr-hint">Changes what this window shows, not the sequence.</small></label></div>`;
    }).join('');
    const follow = names.length > 1 ? `<label class="cr-f"><span>Select the default sequence level</span><select data-creator="follow" aria-label="The default sequence level">${names.map((n) => { const d = (L[n].choices || []).find((ch) => ch.id === L[n].default) || (L[n].choices || [])[0]; return opt(n, (d ? d.label : '?') + ' · ' + L[n].label, (c.follow || (names.indexOf('level') >= 0 ? 'level' : names[0])) === n); }).join('')}</select><small class="cr-hint">The level a step’s Use the sequence’s level binds to; a step can be switched to another afterwards.</small></label>` : '';
    return `<section class="cr-sec"><div class="cr-h"><b>Measurement level</b>${QA.infoBtn('recipe_level', 'About the level a sequence runs at')}</div>`
      + (names.length ? blocks + follow : '<p class="cr-note">None: every step plays the level set in its own settings. Set one here, then press Use the sequence’s level beside a step’s level setting, and that step plays at it.</p>')
      + (!names.length ? `<div class="cr-row"><button type="button" class="tool" data-act="creator-level-add">Set a level</button></div>`
        : `<div class="cr-row"><button type="button" class="tool" data-act="creator-level-add" ${names.length >= 4 ? 'disabled' : ''}>${names.length > 1 ? 'Add another level' : 'Add a second level'}</button></div>`
          + `<p class="cr-hint">A second level is a separate level with a name of its own, set separately and shown as its own pulldown on the card when it has more than one entry. Each step says which level it uses, so one sequence can run some steps at one level and the rest at another: the built-in SBAF headphone set plays eight steps at its level into 330 Ω and eight at its level into 33 Ω. It does not run the sequence again at a second level.</p>`)
      + '</section>';
  };
  C.levelMenu = (l) => { const c = cur(); if (c) { c.menuOpen[l] = true; QA.render(); } };
  const stepWords = (c, i) => {
    const s = c.draft.steps[i], t = C.checked() && c.check.text && c.check.text.steps ? c.check.text.steps[i] : null;
    return (t && t.name) || s.name || title(s.meas);
  };
  const changesHtml = (c) => {
    const ch = c.check && c.check.changes, n = ch && ch.counts ? ch.counts : {};
    const btn = (v, text, k) => `<button type="button" class="cr-sumbtn${c.summary === v ? ' on' : ''}" data-act="creator-summary" data-v="${v}" aria-pressed="${c.summary === v}">${esc(text)} <span class="num">(${n[k] === undefined || n[k] === null ? '…' : n[k]})</span></button>`;
    const head = (i) => `<div class="cr-chg-h">Step ${i + 1}${c.draft.steps[i] ? ', ' + esc(stepWords(c, i)) : ''}</div>`;
    const line = (i, text, dim) => `<button type="button" class="cr-chg-line${dim ? ' dim' : ''}" data-act="creator-step-open" data-i="${i}">${esc(text)}</button>`;
    let body = '';
    if (!ch) body = `<p class="cr-note">${c.checkErr ? 'Not worked out: the app couldn’t check the sequence.' : 'Working it out…'}</p>`;
    else if (c.summary === 'original' && c.original) {
      const fo = ch.fromOriginal || { recipe: [], steps: [] };
      const rec = (fo.recipe || []).map((e) => `<div class="cr-chg-line dim">${esc(e.text || (e.field + ': ' + show(e.was) + ' → ' + show(e.now)))}</div>`).join('');
      const steps = (fo.steps || []).map((e) => {
        if (e.change === 'added') return head(e.step) + line(e.step, 'Added');
        if (e.change === 'removed') return `<div class="cr-chg-h">Step ${e.was + 1} of “${esc(c.originalName)}”</div><div class="cr-chg-line dim">Taken out: ${esc(e.name || '')}</div>`;
        return head(e.step) + (e.fields || []).map((f) => line(e.step, f.text || ((f.label || f.field || (f.group ? f.group + '.' + f.key : '')) + ': ' + show(f.was) + ' → ' + show(f.now)))).join('');
      }).join('');
      body = rec || steps ? (rec ? '<div class="cr-chg-h">The sequence</div>' + rec : '') + steps : `<p class="cr-note">Nothing: it is as “${esc(c.originalName)}” is.</p>`;
    } else {
      const by = {};
      (ch.fromDefaults || []).forEach((e) => { (by[e.step] = by[e.step] || []).push(e); });
      const keys = Object.keys(by).map(Number).sort((a, b) => a - b);
      body = keys.length ? keys.map((i) => `<div class="cr-chg">${head(i)}${by[i].map((e) => line(i, e.text || ((e.label || e.key) + ': ' + show(e.value)), e.inEffect === false)).join('')}</div>`).join('')
        : '<p class="cr-note">Nothing: every setting is the app’s default.</p>';
    }
    return `<section class="cr-sec"><div class="cr-h"><b>Changes</b>${QA.infoBtn('recipe_changes', 'About the change summary')}</div>`
      + `<div class="cr-sumbtns">${btn('defaults', 'Away from the app’s defaults', 'fromDefaults')}${c.original ? btn('original', 'Changed from “' + c.originalName + '”', 'fromOriginal') : ''}</div>${body}</section>`;
  };
  const sideHtml = (c) => {
    const d = c.draft, st = QA.S.server, chk = c.check, text = C.checked() && chk.text ? chk.text : null, hasLv = !!Object.keys(d.levels || {}).length;
    const topic = QA.S.ui.topic && QA.S.ui.topicIn === 'creator' && QA.topicBox ? QA.topicBox(QA.S.ui.topic) : '';
    const copy = c.mode === 'edit' ? '' : `<section class="cr-sec"><label class="cr-f"><span>Copy from</span><select data-creator="copyFrom" aria-label="Copy from a sequence">${opt('', 'Nothing: start from the defaults', !c.copyFrom)}${recipeOpts(c.copyFrom)}${opt('*file', 'From a file', false)}</select></label>`
      + `<div class="cr-row"><button type="button" class="tool" data-act="creator-from-file" title="A sequence file (.json): opened here, saved only when you save">From a file</button></div>`
      + (c.originalName ? `<p class="cr-note">${c.mode === 'import' ? 'From the file ' + esc(c.fileName) : 'A copy of “' + esc(c.originalName) + '”'}: nothing is saved until you save it.</p>` : '') + '</section>';
    const clash = chk && chk.clash && c.mode !== 'edit' ? (chk.clash.builtin ? 'A built-in sequence has this name: choose another.' : 'A sequence of yours already has this name, or its file name: saving asks whether to overwrite it.') : '';
    const nameNote = (chk && chk.id && c.mode !== 'edit' ? 'Its file: ' + chk.file + '.' : '') + (clash ? ' ' + clash : '');
    const dut = (d.session || {}).dut || '';
    const about = text && hasLv && text.about && text.about !== d.about ? `<p class="cr-note">At the level shown: ${esc(text.about)}</p>` : '';
    const steps = d.steps.map((s, i) => `<li><button type="button" class="cr-step${i === c.open ? ' on' : ''}" data-act="creator-step-open" data-i="${i}" aria-current="${i === c.open}"><span class="num muted">${i + 1}</span><span class="grow"><b>${esc(stepWords(c, i))}</b><small>${esc(title(s.meas))}${s.load ? ' · ' + esc(QA.ohms(s.load)) : ''}${s.ask ? ' · an instruction first' : ''}${s.note ? ' · asks for a reading' : ''}</small></span></button></li>`).join('');
    return `<div class="cr-side">${topic}${copy}`
      + `<section class="cr-sec"><label class="cr-f"><span>Name</span><span class="field"><input id="crName" data-creator="name" data-live value="${esc(d.name)}" placeholder="for example, My valve amplifier" maxlength="80" aria-label="The sequence’s name" autocomplete="off" spellcheck="false"></span></label>`
      + (nameNote ? `<p class="cr-note">${esc(nameNote)}</p>` : '')
      + `<label class="cr-f"><span>About</span><textarea id="crAbout" data-creator="about" data-live maxlength="1000" placeholder="What it measures, and for what kind of device" aria-label="What the sequence is about">\n${esc(d.about)}</textarea></label>${about}`
      + `<label class="cr-f"><span>Needs</span><textarea id="crNeeds" data-creator="needs" data-live maxlength="1000" placeholder="The loads and cables it asks for" aria-label="What the sequence needs">\n${esc(d.needs)}</textarea></label>`
      + `<label class="cr-f"><span>Before it starts</span><textarea id="crBefore" data-creator="before" data-live maxlength="1000" placeholder="What to set or know first, such as a warm-up or the volume. Shown with a Done tick when you press Run" aria-label="What to set or know before it starts">\n${esc(d.before || '')}</textarea></label>`
      + `<label class="cr-f"><span>Runs with</span><select data-creator="dut" aria-label="What the sequence runs with">${opt('device', 'A device between the outputs and inputs', dut === 'device')}${opt('none', 'Cables only, no device', dut === 'none')}${opt('', 'Either', !dut)}</select></label></section>`
      + levelsHtml(c)
      + `<section class="cr-sec"><div class="cr-h"><b>Steps</b><span class="muted num">${d.steps.length} of ${MAX_STEPS} at most</span>${QA.infoBtn('recipe_step', 'About a sequence’s steps')}</div><ol class="cr-steps">${steps}</ol>`
      + `<div class="cr-row"><select data-creator="addMeas" aria-label="The measurement of the step to add">${QA.MEAS.filter((x) => x !== 'imp').map((x) => opt(x, title(x), x === c.addMeas)).join('')}${opt('rest', 'Timed rest', c.addMeas === 'rest')}</select><button type="button" class="tool" data-act="creator-step-add" ${d.steps.length >= MAX_STEPS ? 'disabled' : ''}>Add a step</button></div></section>`
      + changesHtml(c) + '</div>';
  };
  // (0.52.0) a timed rest: its name and how long it waits, the outputs silent, before the step after it
  const restHtml = (c) => {
    const d = c.draft, i = c.open, s = d.steps[i], fe = c.fieldErr[i + ':seconds'];
    return `<div class="cr-main"><div class="cr-stephead"><b class="num">Step ${i + 1} of ${d.steps.length}</b><b>Timed rest</b>`
      + `<button type="button" class="tool" data-act="creator-step-move" data-i="${i}" data-d="-1" ${i ? '' : 'disabled'} title="Earlier" aria-label="Move the step earlier">↑</button>`
      + `<button type="button" class="tool" data-act="creator-step-move" data-i="${i}" data-d="1" ${i < d.steps.length - 1 ? '' : 'disabled'} title="Later" aria-label="Move the step later">↓</button>`
      + `<button type="button" class="tool" data-act="creator-step-dup" data-i="${i}" title="The same step again, to change" ${d.steps.length >= MAX_STEPS ? 'disabled' : ''}>Duplicate</button>`
      + `<button type="button" class="tool" data-act="creator-step-del" data-i="${i}" ${d.steps.length > 1 ? '' : 'disabled'}>Remove</button>`
      + `<span class="muted" style="order: 1; flex: 1 1 100%; margin-bottom: -4px">Step name</span><span class="field"><input id="crStepName" data-cs="name" data-i="${i}" data-live value="${esc(s.name || '')}" placeholder="Rest, the outputs silent" maxlength="80" aria-label="The step’s name"></span></div>`
      + `<section class="cr-box"><div class="cr-grid"><label class="cr-f"><span>Length, seconds</span><span class="field cr-short${fe ? ' bad' : ''}"><input class="num" data-cs="seconds" data-i="${i}" value="${esc(fe ? fe.typed : String(s.seconds === undefined ? 120 : s.seconds))}" aria-label="How long the rest lasts, in seconds"></span><small class="cr-hint">From 5 to 3600 s. The run waits this long with the outputs silent, counting down, then goes on by itself; Skip this rest goes on at once.</small></label></div>`
      + (fe ? `<div class="hint bad">${esc(fe.text)}</div>` : '')
      + `<p class="cr-note">A rest runs right before the step after it, and not at all when that step is turned off. It has no tick of its own, and can’t be the last step.</p></section></div>`;
  };
  const stepHtml = (c) => {
    if (((c.draft.steps[c.open] || {}).meas) === 'rest') return restHtml(c);
    const st = QA.S.server, d = c.draft, i = c.open, s = d.steps[i], m = s.meas, f = sch(m), base = s.base || 'page';
    const ctx = C.ctx(c, i), S = ctx.S, lim = sch('limits')[m];
    const limitUnit = lim ? (m === 'noise' && S.noise && S.noise.grade && S.noise.grade !== 'Level' ? 'dB' : lim.unit) : '';
    const fe = (k) => c.fieldErr[i + ':' + k];
    const fieldVal = (k, v) => (fe(k) ? fe(k).typed : v === null || v === undefined || v === false ? '' : String(v));
    const words = C.checked() && c.check.text && c.check.text.steps && c.check.text.steps[i] ? c.check.text.steps[i] : null;
    const presets = ((st.presets || {})[m] || []).map((p) => p.name);
    if (s.preset && presets.indexOf(s.preset) < 0) presets.push(s.preset);
    const others = Object.keys(s.settings || {}).filter((g) => g !== m).map((g) => (QA.titles[g] || g) + ': ' + Object.keys(s.settings[g] || {}).map((k) => ((sch(g)[k] || {}).label || k) + ' ' + show(s.settings[g][k])).join(', '));
    const proj = !!st.project;
    let panels = '';
    try { panels = QA.panels(m, { creator: ctx }); } catch (e) { QA.report('creator', e); panels = `<p class="hint bad">${esc(title(m))}’s settings couldn’t be drawn: ${esc((e && e.message) || e)}</p>`; }
    // The step's bench side (what happens before its measurement starts), its grading, and how its settings are taken:
    // every field carries a line saying what goes in it, so the box reads without the help.
    const hint = (t) => `<small class="cr-hint">${t}</small>`;
    const group = (head, lead) => `<div class="cr-gh"><b>${head}</b>${lead ? `<span class="cr-hint">${lead}</span>` : ''}</div>`;
    const box = `<section class="cr-box">`
      + group('Before the step runs', 'What you set up on the bench before this measurement starts: the sequence pauses for it. Empty fields: nothing to set up, the step starts straight away.')
      + `<div class="cr-grid">`
      + `<label class="cr-f cr-wide"><span>Load to connect</span><span class="field cr-short${fe('load') ? ' bad' : ''}"><input class="num" data-cs="load" data-i="${i}" value="${esc(fieldVal('load', s.load))}" placeholder="No change" aria-label="The load this step needs, ohms" spellcheck="false"><span>Ω</span></span>${hint('Enter a load only when this step needs a different one from the step before: the sequence pauses and asks for it to be connected, and saves the run with that load. Left empty, the load already connected stays.')}</label>`
      + `<label class="cr-f cr-wide"><span>Instruction shown first</span><textarea id="crAsk" class="cr-asktext" rows="3" data-cs="ask" data-i="${i}" data-live placeholder="None" maxlength="300" aria-label="The instruction shown before the step" spellcheck="false">\n${esc(s.ask || '')}</textarea>${hint('Put on the screen before the step, with the outputs off and a Continue button: for example “Short the amplifier’s inputs” or “Let it warm up for a quarter of an hour”. Each line is a step of its own, numbered; a first line ending in a colon is its heading.')}</label>`
      // a cable swap is a step of its own: on a step that also changes the wiring or the load, not offered, and why
      + ((s.ask || s.bench) && ((s.settings || {}).path && Object.keys(s.settings.path).length || (s.load !== null && s.load !== undefined && s.load !== ''))
        ? `<label class="cr-f cr-wide"><span>The bench change drawn with it</span><span class="hint">${esc('None: a cable swap is a step of its own. Put the wiring or load change in the step before it.')}</span></label>`
        : '')
      + ((s.ask || s.bench) && !((s.settings || {}).path && Object.keys(s.settings.path).length || (s.load !== null && s.load !== undefined && s.load !== '')) ? `<label class="cr-f cr-wide"><span>The bench change drawn with it</span><select data-cs="bench" data-i="${i}" aria-label="The bench change drawn with the instruction">${opt('', 'None drawn', !s.bench)}${opt('swap', 'The leads at the analyzer’s inputs crossed, left for right', s.bench === 'swap')}${opt('swapBack', 'The leads at the analyzer’s inputs put back', s.bench === 'swapBack')}</select>${hint('With a change chosen, the stop draws the bench as it is to be and lists each lead to move, made from the hookup itself; the instruction’s words are shown above them.')}</label>` : '')
      + (i > 0 || s.askAfterPrevious ? `<label class="cr-f cr-wide"><span>The instruction undoes the step before</span><select data-cs="askAfterPrevious" data-i="${i}" aria-label="Whether the instruction undoes what the step before changed on the bench">${opt('no', 'No: shown whenever the step runs', !s.askAfterPrevious)}${opt('yes', 'Yes: shown only right after the step before', !!s.askAfterPrevious)}</select>${hint('Yes for an instruction that puts back what the step before changed on the bench: “Connect the analyzer’s outputs to the inputs again” after “Short the inputs”. It is shown right after the step before, whenever that runs, and nowhere else: in a run at each entry in turn where this step doesn’t come next (it runs after the last round), before whatever does. A single run shows it as ever.')}</label>` : '')
      + (i > 0 || s.usesPrevious ? `<label class="cr-f cr-wide"><span>Uses the result of the step before</span><select data-cs="usesPrevious" data-i="${i}" aria-label="Whether the step takes a value from the result of the step before">${opt('no', 'No', !s.usesPrevious)}${opt('yes', 'Yes: turned off, skipped and run again with it', !!s.usesPrevious)}</select>${hint('Yes where the step takes a value from what the step before measured by a way no setting says: “Turn the volume down to a third of what it reached in the step before”. Turning that step off turns this one off too, an abort of it skips this one, and running this one again runs that one with it.')}</label>` : '')
      + `<label class="cr-f cr-wide"><span>Reading asked for</span><span class="field"><input id="crNote" data-cs="note" data-i="${i}" data-live value="${esc(s.note || '')}" placeholder="None" maxlength="80" aria-label="What the step asks to have typed in, saved with its run" spellcheck="false"></span>${hint('The name of something the step asks you to type in at that pause, saved with the run and in the report: for example “Mains volts” or “Bias current”.')}</label>`
      + (Object.keys(d.levels || {}).some((n) => ((d.levels[n] || {}).choices || []).length > 1) || s.series ? `<label class="cr-f cr-wide"><span>In a run at each entry in turn</span><select data-cs="series" data-i="${i}" aria-label="Where the step runs once in a run at each entry in turn">${opt('', 'Where the app puts it', !s.series)}${opt('first', 'Once, in the first round', s.series === 'first')}${opt('last', 'Once, after the last round', s.series === 'last')}</select>${hint('For a step whose settings don’t follow the level, which runs once in the series. The app puts it in the first round, in the sequence’s order, or after the last round where it changes the bench or drives the device to its limits (a maximum output search, a sweep to a distortion stop or to the inputs’ limit), unless its own instruction, not marked as undoing the step before, comes right after a step with one in the first round. A step that follows the level runs in every round, whatever this says.')}</label>` : '')
      + `</div>`
      + group('Pass or fail', lim ? 'How the step’s reading is judged.' : `${esc(title(m))} has no limit to grade against: the step is run and saved, not judged.`)
      + (lim ? `<div class="cr-grid"><label class="cr-f${s.limit === false ? ' cr-wide' : ''}"><span>Limit check</span><select data-cs="graded" data-i="${i}" aria-label="Limit check">${opt('yes', 'Limit checking enabled', s.limit !== false)}${opt('no', 'Limit checking disabled', s.limit === false)}</select>${hint(s.limit !== false ? 'Checked against an applicable limit when the reading can be judged: pass or fail.' : 'The reading is saved as it is: for a step that isn’t a pass or a fail, such as a sweep taken up to clipping.')}</label>`
        + (s.limit !== false ? `<label class="cr-f"><span>Limit</span><span class="field${fe('limit') ? ' bad' : ''}"><input class="num" data-cs="limit" data-i="${i}" value="${esc(fieldVal('limit', s.limit))}" placeholder="The project’s" aria-label="The step’s limit, ${esc(limitUnit)}" spellcheck="false"><span>${esc(limitUnit)}</span></span>${hint(m === 'noise' ? 'A number here is a level in dBV, and the step grades the noise level whatever grade the page has, unless the step’s settings or its preset set Noise limit metric to SNR: then it is an SNR floor in dB. Empty: the project’s limit when Limits is on as the run starts and as the step runs, as set on the Noise &amp; hum page, where it was set while that page graded the same (the S/N, or the level), whatever grade the page has been switched to since; where it graded the other, its limit is the other quantity, and the step has no limit. With Limits off then the step isn’t graded, so it never fails.' : (m === 'fr' ? 'A step passes while the response stays within ± this, in dB. ' : 'A step passes at or below this, in the measurement’s own unit. ') + 'Left empty, the step takes the project’s limit for this measurement, as set on its page, if Limits is on when the run starts and when the step runs. With Limits off, the step isn’t graded, so it never fails.')}</label>`
          + `<label class="cr-f"><span>On a fail</span><select data-cs="onFail" data-i="${i}" aria-label="What a fail does">${opt('continue', 'Carry on', s.onFail !== 'stop')}${opt('stop', 'Stop the sequence', s.onFail === 'stop')}</select>${hint('Whether the sequence goes on to the next step or stops here when this one fails, or couldn’t be graded (the input clipped, or no signal). A step that takes the project’s limit isn’t graded while Limits is off, so it never fails and never stops the sequence.')}</label>` : '') + `</div>` : '')
      + group('The measurement’s settings')
      + `<div class="cr-grid">`
      + `<label class="cr-f cr-wide"><span>Settings this step does not set</span><select data-cs="base" data-i="${i}" aria-label="Settings this step does not set">${opt('defaults', 'Reset to the app’s defaults', base === 'defaults')}${opt('page', 'Leave as set on ' + pageOf(m), base === 'page')}</select>${hint(base === 'defaults' ? 'Before the step runs, these settings are reset to the app’s defaults. The step then measures the same way every time. ' + (m === 'gen' ? 'The file chosen to play, the graph’s view and the display options do not change.' : 'The graph’s view and display options do not change.') : 'When the step runs, these settings are used as set on ' + esc(pageOf(m)) + '. Their current values are shown below.')}</label>`
      + `<label class="cr-f"><span>Start from a preset</span><select data-cs="preset" data-i="${i}" aria-label="A preset the step puts on the page first">${opt('', 'None', !s.preset)}${presets.map((p) => opt(p, p, p === s.preset)).join('')}</select>${hint(presets.length ? 'A preset of the measurement’s page, put on first; the step’s own settings go on top of it.' : 'None saved yet: presets are made on a measurement’s page (Presets), and a step can put one on first.')}</label>`
      + `</div>${(fe('load') || fe('limit')) ? `<div class="hint bad">${esc((fe('load') || fe('limit')).text)}</div>` : ''}`
      + `<div class="cr-row">${proj ? `<button type="button" class="tool" data-act="creator-take-page" data-i="${i}" title="Copies the current settings of ${esc(pageOf(m))} into this step">Take the page’s settings</button>` : ''}<button type="button" class="tool" data-act="creator-step-defaults" data-i="${i}" title="Removes the plain values set in this step. When the step runs, the settings that it does not set are reset to the app’s defaults. Values that follow the level or are worked out when the step runs are not removed.">Back to defaults</button>${QA.infoBtn('recipe_step', 'About a sequence’s steps')}</div>`
      + `<p class="cr-note">Settings tagged Set here are saved in the sequence. When the step runs, settings ${base === 'defaults' ? 'without a tag are reset to the app’s defaults' : 'tagged The page’s are used as set on ' + esc(pageOf(m))}. Click × to remove a setting from the step.${others.length ? ' Also set by this step, saved as it came: ' + esc(others.join('; ')) + '.' : ''}</p></section>`;
    return `<div class="cr-main"><div class="cr-stephead"><b class="num">Step ${i + 1} of ${d.steps.length}</b>`
      + `<select data-cs="meas" data-i="${i}" aria-label="The step’s measurement">${QA.MEAS.filter((x) => x !== 'imp').map((x) => opt(x, title(x), x === m)).join('')}</select>`
      + `<button type="button" class="tool" data-act="creator-step-move" data-i="${i}" data-d="-1" ${i ? '' : 'disabled'} title="Earlier" aria-label="Move the step earlier">↑</button>`
      + `<button type="button" class="tool" data-act="creator-step-move" data-i="${i}" data-d="1" ${i < d.steps.length - 1 ? '' : 'disabled'} title="Later" aria-label="Move the step later">↓</button>`
      + `<button type="button" class="tool" data-act="creator-step-dup" data-i="${i}" title="The same step again, to change" ${d.steps.length >= MAX_STEPS ? 'disabled' : ''}>Duplicate</button>`
      + `<button type="button" class="tool" data-act="creator-step-del" data-i="${i}" ${d.steps.length > 1 ? '' : 'disabled'}>Remove</button>`
      + `<span class="muted" style="order: 1; flex: 1 1 100%; margin-bottom: -4px">Step name</span><span class="field"><input id="crStepName" data-cs="name" data-i="${i}" data-live value="${esc(s.name || '')}" placeholder="${esc(title(m))}" maxlength="80" aria-label="The step’s name" spellcheck="false"></span></div>`
      + (words && words.name && words.name !== s.name ? `<p class="cr-note">Named “${esc(words.name)}” in a run${Object.keys(d.levels || {}).length ? ', at the level shown' : ''}.</p>` : '')
      + box
      + (f && Object.keys(f).length ? `<div class="panels cr-panels" data-creator-step="${i}">${panels}</div>` : '') + '</div>';
  };
  C.view = () => {
    const c = cur();
    if (!c) return '';
    const st = QA.S.server, d = c.draft, chk = c.check, name = String(d.name || '').trim();
    if (c.open >= d.steps.length || c.open < 0) c.open = 0;
    const heading = c.mode === 'edit' ? 'Edit “' + (c.originalName || name) + '”' : c.mode === 'import' ? 'Import “' + (c.fileName || name || 'a sequence file') + '”' : 'Create a sequence';
    const file = c.mode === 'edit' ? c.id + '.json' : chk && chk.file ? chk.file : '';
    const where = file ? (c.mode === 'edit' ? 'Saves over ' : 'Saves as ') + file + ' in ' + (st.recipeFolder || 'the app’s sequences') : 'Its file is named after it, in ' + (st.recipeFolder || 'the app’s sequences');
    // Save waits for the app's answer on the draft as it is now; when the check itself failed, saving checks it again
    const answered = c.checkRev === c.rev, now = answered && !c.checkErr && !!chk;
    const problem = now && !chk.ok ? (chk.problem ? chk.problem.message : (chk.problems || [])[0] ? (chk.problems[0].message) : '') : '';
    const block = !name ? 'Give the sequence a name first.' : !answered ? 'Checking the sequence…' : problem ? 'Not saved as it stands: ' + sentence(problem) : '';
    const clash = c.mode === 'edit' && now && chk.clash ? (chk.clash.builtin ? '“' + name + '” is a built-in sequence’s name, and built-in sequences are read-only: choose another name.' : 'Another sequence of yours (' + chk.clash.file + ') is called that: choose another name.') : '';
    const why = block || clash;
    const head = `<div class="cr-top"><h2>${esc(heading)}</h2>${QA.infoBtn('recipe_creator', 'About the sequence editor')}<span class="cr-where">${esc(where)}</span>`
      + `<button type="button" class="plain${c.cancelArm ? ' danger' : ''}" data-act="creator-close">${c.cancelArm ? 'Click again to discard changes' : 'Cancel'}</button>`
      + (c.mode === 'edit' ? `<button type="button" class="plain" data-act="creator-save" data-as="new" ${block ? 'disabled' : ''} title="${esc(block || 'Save it as another sequence of yours, under its name; this one stays as it was')}">Save as a new sequence</button>` : '')
      + `<button type="button" class="primary" data-act="creator-save" ${why ? 'disabled' : ''} title="${esc(why || (c.mode === 'edit' ? 'Save it over ' + c.id + '.json' : 'Save it in the sequence folder: it is on Test sequences at once, and in the lists it fits'))}">Save the sequence</button></div>`;
    let ask = '';
    if (c.ask) {
      const a = c.ask;
      const words = a.kind === 'builtin' ? '“' + name + '” is a built-in sequence’s name, and built-in sequences are read-only. Change the name.'
        : a.by === 'id' ? 'This name makes the file ' + a.file + ', which holds your sequence “' + (a.name || '') + '”. Change the name, or overwrite it?'
          : a.by === 'file' ? 'A file of that name, ' + a.file + ', is in the sequence folder but couldn’t be read (' + (a.error || 'it isn’t a sequence') + '). Change the name, or overwrite it?'
            : 'A sequence of yours is already called “' + (a.name || name) + '” (' + a.file + '). Change the name, or overwrite it?';
      ask = `<div class="cr-ask" role="alertdialog" aria-label="The name is taken"><p>${esc(words)}</p><button type="button" class="plain" data-act="creator-rename">Change the name</button>`
        + (a.kind === 'builtin' ? '' : '<button type="button" class="primary" data-act="creator-overwrite">Overwrite it</button>') + '</div>';
    }
    const msgs = [];
    if (c.err) msgs.push(`<div class="cr-msg bad">${esc(sentence(c.err))}</div>`);
    if (chk && (chk.problem || (chk.problems || []).length)) {
      const items = (chk.problem ? [`<li>${esc(sentence(chk.problem.message))}</li>`] : []).concat((chk.problems || []).map((p) => `<li><button type="button" class="cr-chg-line" data-act="creator-step-open" data-i="${p.step}">Step ${p.step + 1}, ${esc(((sch(p.group)[p.key] || {}).label || p.key))}: ${esc(p.message)}</button></li>`));
      msgs.push(`<div class="cr-msg bad"><b>Not saved as it stands.</b><ul>${items.join('')}</ul></div>`);
    }
    if (c.checkErr) msgs.push(`<div class="cr-msg">The app couldn’t check the sequence as it stands (${esc(c.checkErr)}). Saving checks it again.</div>`);
    return `<div class="cr-sheet" role="dialog" aria-modal="true" aria-label="${esc(heading)}">${head}${ask}${msgs.join('')}<div class="cr-body">${sideHtml(c)}${stepHtml(c)}</div></div>`;
  };
})();
