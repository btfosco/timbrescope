'use strict';
// The recipe creator: a sheet over the window, opened from the welcome screen (no project open) or the Recipes page.
// It holds a draft recipe in the form a recipe file keeps (docs/api.md, Recipes) and shows, for the step that is open,
// every run and analysis setting of its measurement with that page's own panels (panels.js, creator mode). Every field
// is at the app's default (the schema's) until it is changed here: a step runs with those defaults and its own settings,
// and nothing from the measurement's page (0.57.0). A preset puts its values in the step (POST /api/v1/recipes/load-preset);
// the sequence never holds its name. After every change the app checks the draft (POST /api/v1/recipes/check): its
// problems, what each step runs with, a step's words at a level, what a value worked out at run time comes to, and the
// change summary all come from that answer, and so does what saving a sequence of an earlier version changes. The window
// never fills a placeholder, works a level out or sets a step up itself: until an answer comes, a setting changed here is
// shown as typed over the last one. Clicks come through main.js (QA.on), which calls QA.creator.
(() => {
  const QA = window.QA, esc = QA.esc;
  const C = QA.creator = {};
  const clone = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const has = (o, k) => !!o && typeof o === 'object' && Object.prototype.hasOwnProperty.call(o, k);
  const cap = (t) => (t ? t.charAt(0).toUpperCase() + t.slice(1) : '');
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
  // What a step leaves as the project has it, unless it sets it itself, and what of that a step can't set: the program's
  // own lists (GET /schema, steps)
  const listed = (which, g, k) => ((((QA.S.schema || {}).steps || {})[which] || {})[g] || []).indexOf(k) >= 0;
  const projectOwn = (g, k) => listed('projectOwn', g, k);
  const neverSet = (g, k) => listed('notInSteps', g, k);
  // The default of a setting where the rest of its group is G: the schema's, but for one that hangs on another setting (the
  // window with an outside source, a list of levels in volts: the app's table, GET /schema, defaultWhen)
  const defaultIn = (g, k, G) => {
    const f = sch(g)[k] || {}, is = (x) => (G && G[x] !== undefined ? G[x] : (sch(g)[x] || {}).default);
    const row = (((QA.S.schema || {}).defaultWhen || {})[g + '.' + k] || []).find((r) => Object.keys(r.when).every((x) => is(x) === r.when[x]));
    return row ? row.default : f.default;
  };
  // What step i may play, over every choice of which other steps run (recipes.may_play, sources: one rule, and one test holds both to
  // it): {generator, dac, source: the DAC's source it may have, by: the other steps that set one,
  // files: every source it may have is test files}. Its own Signal source, else that of
  // a step before it, or the project's: a step that is turned off or skipped sets nothing. In a run of more than one round a step after
  // it counts too; and one whose result it uses runs whenever it does, so nothing from before that one reaches it
  const sourceOf = (st) => { const v = ((st.settings || {}).dac || {}).source; return v === undefined || isTok(v) ? null : v; };
  const digital = (v) => QA.DAC_DIGITAL.indexOf(v) >= 0;
  const uses = (steps, i) => {                              // (recipes.depends_on, needed_by)
    const out = [], todo = [i], before = (k, is) => { for (let j = k - 1; j >= 0; j--) if (steps[j].meas !== 'rest' && is(steps[j].meas)) return [j]; return []; };
    while (todo.length) {
      const k = todo.pop(), st = steps[k];
      before(k, (m) => m === 'thd' && /"fromGain"/.test(JSON.stringify(st.settings || {}))).concat(before(k, (m) => m === 'dac' && st.meas !== 'dac'), before(k, () => st.usesPrevious === true))
        .forEach((j) => { if (out.indexOf(j) < 0) { out.push(j); todo.push(j); } });
    }
    return out;
  };
  C.mayPlay = (c, i) => {
    const d = c.draft, steps = d.steps, m = steps[i].meas, own = sourceOf(steps[i]), page = QA.S.server.project ? ((QA.S.server.settings || {}).dac || {}).source : '';
    if (QA.DAC_ONLY.indexOf(m) < 0 && QA.DAC_CAPABLE.indexOf(m) < 0) return { generator: true, dac: false, source: null, by: [], files: false };
    const rounds = !!d.everyFormat || Object.keys(d.levels || {}).some((n) => !d.levels[n].switch && (d.levels[n].choices || []).length > 1), sure = uses(steps, i), by = [];
    let all = own !== null ? [own] : [];
    if (own === null) {
      let k = rounds ? steps.length : i;
      while (--k >= 0) if (k !== i && sourceOf(steps[k]) !== null) { by.unshift(k); all.push(sourceOf(steps[k])); if (!rounds && sure.indexOf(k) >= 0) break; }
      if (k < 0) all = all.concat([page]);
    }
    const files = all.every((x) => x === 'Test files');       // (their player then decides how DSD travels: recipes.not_used)
    if (QA.DAC_ONLY.indexOf(m) >= 0) return { generator: false, dac: true, source: null, by: [], files };
    return { generator: all.some((x) => !digital(x)), dac: all.some(digital), source: all.find(digital) || null, by, files };
  };
  const runs = (f) => !!f && (f.kind === 'run' || f.kind === 'analysis');
  const sentence = (t) => { const s = String(t || '').trim(); return s ? s.charAt(0).toUpperCase() + s.slice(1) + (/[.!?…]$/.test(s) ? '' : '.') : ''; };
  const show = (v) => (v === null || v === undefined ? 'nothing' : isTok(v) ? 'a value worked out when it runs' : typeof v === 'boolean' ? (v ? 'On' : 'Off') : String(v));
  const shownAs = (g, k, v) => (isTok(v) || v === null || v === undefined || v === '' || typeof v === 'boolean' ? show(v) : typeof v === 'number' ? QA.termChoice(g, k, v).replace('-', '−') + ((sch(g)[k] || {}).unit ? ' ' + sch(g)[k].unit : '') : QA.termChoice(g, k, v));
  const MAX_STEPS = 40;

  // (0.52.0) a timed rest: a name and its length, nothing else (recipes.check)
  C.blankStep = (meas) => (meas === 'rest' ? { name: '', meas: 'rest', seconds: 120 }
    : { name: '', meas: meas || 'thd', settings: {}, load: null, ask: '', note: '', limit: null, onFail: 'continue' });
  C.blank = () => ({ name: '', about: '', needs: '', session: { dut: 'device' }, steps: [C.blankStep()] });
  const fresh = (mode) => ({ mode, id: null, original: null, originalId: null, originalName: '', fileName: '', draft: C.blank(), open: 0, check: null, checkRev: -1, checkErr: null, rev: 0,
    ask: null, err: null, picks: {}, menuOpen: {}, typing: {}, before: new Map(), limits: new Map(),      // typing: the project's typed settings whose field is open; before, limits: the step's box or bar opened or closed by hand
    origin: QA.S.server && QA.S.server.project ? 'project' : 'welcome', fieldErr: {}, summary: 'defaults', addMeas: 'thd', follow: '', copyFrom: '',
    nameTyped: false, cancelArm: false, initial: '', said: new Map(),         // said: the line under a step's presets, by step
    older: [], olderOk: false, setups: new Map(), wants: [], loading: new Map() });      // older: what saving it changes; setups: what each step ran with in the last answer; loading: the preset last asked for, by step

  // A recipe as the creator holds it: the file's form. Whatever the app adds for reading (its id and file, the words at a
  // level, the templates beside them) is taken off; a template, where one came, is put back in place of the words.
  const presetsOf = (m) => (QA.S.server && QA.S.server.presets && QA.S.server.presets[m]) || [];
  const DROP = ['id', 'kind', 'file', 'order', 'made', 'changed', 'builtin', 'format', 'version', 'picks', 'levelText', 'aboutTpl', 'needsTpl', 'beforeTpl', 'older'];
  // (`base`, of a file from before 0.57.0, is not used; a preset that such a step names stays until the app has said what
  // becomes of it: C.settle)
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
      delete x.base;
      if (!x.preset) delete x.preset;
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
          + (out.length === 1 ? 'It comes' : 'They come') + ' back when Level location is Device output again');
      }
      if (a.list.length) A[n] = a; else delete A[n];
    });
    return said.length ? said.join('. ') + '.' : '';
  };

  // -- a sequence of an earlier version ------------------------------------------------------------------------------------------
  // It may name a preset, or state what only the project states since 0.57.0. The app gives its steps as saving it would
  // make them, and what that changes (the check's `older`): the draft takes those steps. A step whose preset is missing
  // keeps the name, which stops Save, until the person says what to do with it.
  const isOlder = (d) => d.steps.some((st) => !!st.preset || Object.keys(st.settings || {}).some((g) => Object.keys(st.settings[g] || {}).some((k) => neverSet(g, k))));
  const settled = async (d) => {
    const out = { draft: d, older: [], said: new Map() };
    if (!isOlder(d)) return out;
    const o = (await QA.post('/api/v1/recipes/check', { recipe: C.body({ draft: d }) })).older;
    if (!o) return out;                                // (it isn't sound: the check of the draft says why)
    const was = d.steps;
    d.steps = asDraft({ steps: o.steps }).steps;
    d.steps.forEach((st, i) => { if (was[i].preset && !st.preset) out.said.set(st, { text: 'Loaded the step’s preset, “' + was[i].preset + '”.' }); });
    out.older = o.changes.map((x) => ({ st: d.steps[x.step], meas: d.steps[x.step].meas, items: x.items }));
    return out;
  };
  // What saving changes, for the steps still in the draft: an item goes once the step states that setting (or its limit) itself
  C.older = (c) => c.older.map((x) => ({ i: c.draft.steps.indexOf(x.st), items: x.st.meas !== x.meas ? [] : x.items.filter((it) => (it.group === 'limits' ? x.st.limit === null || x.st.limit === undefined : !has((x.st.settings || {})[it.group], it.key))) }))
    .filter((x) => x.i >= 0 && x.items.length).sort((a, b) => a.i - b.i);
  C.missing = (c) => c.draft.steps.map((st, i) => ({ i, name: st.preset })).filter((x) => !!x.name);
  // Continue without the preset: the step has only its own settings
  C.dropPreset = (i) => {
    const c = cur(), st = c && c.draft.steps[+i];
    if (!st || !st.preset) return;
    c.said.set(st, { text: 'The step has only its own settings, without the preset “' + st.preset + '”.' });
    delete st.preset;
    C.changed();
  };

  // -- opening and closing ---------------------------------------------------------------------------------------------------
  const load = async (c, id, copy, unchanged) => {
    let raw, got;
    try { raw = await QA.get('/api/v1/recipes/' + id, { raw: 1 }); got = await settled(asDraft(raw)); } catch (e) { QA.fail(e); return false; }
    if (unchanged && !unchanged()) { QA.toast('“' + raw.name + '” was not copied, because you changed the sequence in the meantime.', 9000); QA.render(); return false; }
    const d = got.draft, original = clone(d);
    if (copy) { d.name = c.nameTyped && String(c.draft.name || '').trim() ? c.draft.name : raw.name + ', copy'; d.from = raw.name; }
    Object.assign(c, { draft: d, original, originalId: raw.id, originalName: raw.name, copyFrom: copy ? raw.id : '', open: 0, picks: defaultPicks(d), fieldErr: {}, typing: {}, menuOpen: {}, ask: null, err: null, aside: {}, said: got.said, older: got.older, olderOk: false, wants: [] });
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
    // (a file of an earlier version: the app says what becomes of it, then the draft is checked)
    if (isOlder(c.draft)) {
      // (changed meanwhile: the answer is for another draft, so the draft as it is now is asked about; what the file
      // itself comes to stays the first answer's)
      const settle = async (d, first) => {
        const rev = c.rev, got = await settled(d);
        if (cur() !== c) return null;
        if (first) { c.original = clone(got.draft); c.initial = JSON.stringify(got.draft); }
        if (c.rev !== rev) return settle(clone(c.draft), false);
        Object.assign(c, { draft: got.draft, said: got.said, older: got.older });
        sortAside(c);
        if (first) c.initial = JSON.stringify(c.draft);
        return null;
      };
      c.settling = settle(asDraft(recipe), true).catch((e) => QA.fail(e)).then(() => { if (cur() === c) { schedule(c, 0); QA.render(); } });
    } else schedule(c, 0);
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
      Object.assign(c, { draft: C.blank(), original: null, originalId: null, originalName: '', copyFrom: '', mode: 'new', picks: {}, open: 0, fieldErr: {}, typing: {}, aside: {}, older: [], olderOk: false, said: new Map(), wants: [] });
      c.draft.name = name;
      C.changed();
      return;
    }
    // (a name typed while the answer was on its way is used; anything else changed meanwhile is never written over)
    const mark = () => JSON.stringify(Object.assign({}, c.draft, { name: '' })), at = mark();
    if (await load(c, v, true, () => mark() === at)) { if (c.mode === 'import') c.mode = 'new'; C.changed(); }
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
    c.resetArm = false;
    c.err = null;
    // (the badge that says so appears without the keyboard going near it: said)
    const now = c.mode === 'edit' && C.dirty(c);
    if (now && !c.saidDirty) QA.say('Unsaved: changed since it was saved');
    c.saidDirty = now;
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
  // The project's settings changed while the editor is open (another window, a script, a sequence that runs): what the editor
  // shows of them, and the app's answer on the draft, are of the settings before, so the draft is checked again as after a change
  // of its own. Looked at as the editor is drawn, whichever way the change came
  const follow = (c) => {
    const st = QA.S.server;
    if (c.seen === st.settings) return;
    const key = JSON.stringify([st.project ? st.project.path : null, st.settings]), moved = c.projectKey !== undefined && c.projectKey !== key;
    c.seen = st.settings;
    c.projectKey = key;
    if (moved) { c.rev += 1; schedule(c, 100); }             // (Reset all, armed: runCheck looks at what it would take out now)
  };
  // What the project's limit comes to for a step that has none of its own, from the app's last answer (projectLimit of the check);
  // null while that is of another draft or another project
  const gradedBy = (c) => JSON.stringify([c.projectKey, c.draft.steps.map((st) => [st.meas, st.limit, st.preset, ((st.settings || {}).noise || {}).grade])]);
  const projectLimit = (c, i) => (c.limitsOf === gradedBy(c) ? ((c.check.steps || [])[i] || {}).projectLimit || null : null);
  const runCheck = async (c) => {
    if (cur() !== c) return;
    follow(c);
    const rev = c.rev, body = { recipe: C.body(c), levels: picksNow(c) };
    if (c.originalId) body.original = c.originalId; else if (c.original) body.original = c.original;
    if (c.mode === 'edit') body.editing = c.id;
    try {
      const r = await QA.post('/api/v1/recipes/check', body);
      if (cur() === c && c.rev === rev) {
        c.check = r;
        c.checkRev = rev;
        if (c.resetArm && c.resetArm.of !== resetOf(c)) c.resetArm = false;
        c.checkErr = null;
        c.limitsOf = gradedBy(c);
        c.draft.steps.forEach((st, i) => { const x = ((r.steps || [])[i] || {}).setup; if (x) c.setups.set(st, { meas: st.meas, setup: x, own: clone(st.settings || {}) }); else c.setups.delete(st); });
        // a setting put back to its default that the app then sets otherwise by itself (a window chosen for an outside
        // source): the person chose the default, so the step states it
        const wants = c.wants;
        c.wants = [];
        let stated = false;
        wants.forEach((w) => {
          const x = c.setups.get(w.st), now = x && x.meas === w.meas && x.setup.settings[w.g] ? x.setup.settings[w.g][w.k] : undefined;
          if (now === undefined || same(now, w.v) || has((w.st.settings || {})[w.g], w.k) || c.draft.steps.indexOf(w.st) < 0) return;
          w.st.settings = w.st.settings || {};
          (w.st.settings[w.g] = w.st.settings[w.g] || {})[w.k] = w.v;
          stated = true;
        });
        if (stated) C.changed(); else QA.render();
      }
    } catch (e) {
      if (cur() === c && c.rev === rev) { c.checkErr = (e && e.message) || String(e); c.checkRev = rev; QA.render(); }
    }
  };
  // The app's answer is for the draft as it is now (not an older one, and the last check didn't fail)
  C.checked = () => { const c = cur(); return !!c && !!c.check && c.checkRev === c.rev && !c.checkErr; };
  // fn with the app's answer for the draft as it is now: at once when it is there, else after checking now (and again,
  // where the draft was changed before the answer came)
  const withAnswer = (c, fn) => {
    if (C.checked()) return fn();
    const rev = c.rev;
    clearTimeout(checkT);
    return runCheck(c).then(() => (cur() !== c ? null : c.rev !== rev ? withAnswer(c, fn) : fn()));
  };

  // -- what a step would run with, and where each value comes from --------------------------------------------------------
  const preview = (c, i, g, k) => { const cs = c.check && c.check.steps && c.check.steps[i]; return cs && cs.preview && cs.preview[g] ? cs.preview[g][k] : undefined; };
  // What the step runs with, as the app's last answer has it (the check's `setup`, from the function that sets a step up for
  // a run), with what has been changed here since over it: a setting stated as stated, one no longer stated at its default.
  // Before the first answer for a step, the project's settings, the app's defaults and the step's own.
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
    const own = step.settings || {}, last = c.setups ? c.setups.get(step) : null, kept = last && last.meas === m ? last : null;
    // (what the answer does not have, all of it before the first one, and the DAC's settings where the step only now may play through one)
    (kept ? [] : [m]).concat(m !== 'dac' && S.dac && !(kept && kept.setup.settings.dac) && C.mayPlay(c, i).dac ? ['dac'] : []).forEach((g) => { Object.keys(sch(g)).forEach((k) => { if (runs(sch(g)[k]) && !projectOwn(g, k)) S[g][k] = clone(sch(g)[k].default); }); });
    if (kept) {
      Object.keys(kept.setup.settings).forEach((g) => { S[g] = Object.assign({}, S[g], clone(kept.setup.settings[g])); });
      Object.keys(kept.own).forEach((g) => { Object.keys(kept.own[g]).forEach((k) => { if (!has(own[g], k) && sch(g)[k] && S[g]) S[g][k] = clone(projectOwn(g, k) || g === 'path' ? QA.S.server.settings[g][k] : sch(g)[k].default); }); });
    }
    Object.keys(own).forEach((g) => {
      if (!S[g] || !isTok(own[g])) return;
      Object.keys(own[g]).forEach((k) => {
        const v = own[g][k];
        if (!isTok(v)) { S[g][k] = clone(v); return; }
        const p = preview(c, i, g, k);
        if (typeof p === 'number' && isFinite(p)) S[g][k] = p;
      });
    });
    // (a default that hangs on another setting: as that one is now. A preset that an older file names may hold its own)
    if (!step.preset) Object.keys((QA.S.schema || {}).defaultWhen || {}).forEach((gk) => { const [g, k] = gk.split('.'); if (g === m && !has(own[g], k)) S[g][k] = clone(defaultIn(g, k, S[g])); });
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
  // The step before step i that states a setting of the project's: it holds for the steps after it as well (the check's setBy)
  const earlier = (c, i, g, k) => {
    for (let j = i - 1; j >= 0; j--) { const st = c.draft.steps[j], own = (st.settings || {})[g]; if (has(own, k) && !isTok(own[k])) return { step: j, name: st.name || title(st.meas), v: own[k] }; }
    return null;
  };
  // What panels.js asks of the creator while it draws a step's panels
  C.ctx = (c, i) => {
    const step = c.draft.steps[i], m = step.meas, own = step.settings || {};
    const j = C.pairs(c)[i], orig = j === undefined ? null : c.original.steps[j];
    const cs = c.check && c.check.steps && c.check.steps[i];
    const names = Object.keys(c.draft.levels || {});
    const stated = (g, k) => has(own[g], k);
    // the DAC page's settings that a step running with a DAC reads (the app says whether it does), and which earlier step
    // set one of the project's
    // (sure: it runs with one whatever the other steps do. Where that hangs on them, `either`: the settings of both are shown)
    const last = c.setups.get(step), kept = last && last.meas === m ? last.setup : null, may = C.mayPlay(c, i), dac = may.dac, sure = !may.generator, either = may.generator && dac;
    const filesChoose = (g, k) => g === 'dac' && k === 'transport' && may.files;
    const mineOf = (g, k) => projectOwn(g, k) && (g === m || (g === 'dac' && dac));
    const setBy = (g, k) => (kept && !stated(g, k) ? kept.setBy[g + '.' + k] || null : earlier(c, i, g, k));
    const P = QA.S.server.settings, none = !QA.S.server.project, SS = C.merged(c, i);
    // (as it plays the one way and the other: what a card works out from the Signal source)
    const as = (source) => (either ? Object.assign({}, SS, { dac: Object.assign({}, SS.dac, { source }) }) : SS), SG = as('Analyzer outputs'), SD = as(may.source);
    const lvName = c.follow || (names.indexOf('level') >= 0 ? 'level' : names[0]);
    const defNow = (g, k) => defaultIn(g, k, SS[g]);
    const lvPick = lvName ? (((c.draft.levels || {})[lvName] || {}).choices || []).find((x) => x.id === picksNow(c)[lvName]) : null;
    return {
      step: i, own, S: SG, SD, either, levelWords: lvPick ? lvPick.label : '', dac: dac && m !== 'dac',
      noProject: none,
      // a setting that only the project states: a line of the block From project, never a control
      fixed(g, k) { return neverSet(g, k); },
      // a setting of the project's that the step may state: the value it has without the step (the project's, or the one that an
      // earlier step set), and whether the step states its own
      project(g, k) {
        if (!mineOf(g, k) || neverSet(g, k)) return null;
        const s = stated(g, k), e = setBy(g, k), by = e ? { step: e.step, name: e.name } : null, was = s && by ? earlier(c, i, g, k) : null;
        return { v: !s ? SS[g][k] : was ? was.v : P[g][k], by, stated: s, none, typing: !!c.typing[i + ':' + g + '.' + k] };
      },
      // what a row is marked for: the setting that the step states in place of the project's or away from the app's default
      mark(g, k) {
        if (!stated(g, k)) return null;
        const v = own[g][k], def = defNow(g, k);
        return isTok(v) ? { kind: 'token', def } : mineOf(g, k) ? { kind: 'project' } : same(v, def) ? null : Object.assign({ kind: 'default', def }, QA.resetGuard(g, k, SS[g], +P.analyzer.rate, def));
      },
      // a value worked out when the step runs has a tag
      tag(g, k) {
        const v = stated(g, k) ? own[g][k] : undefined;
        return isTok(v) ? { cls: 'tok', text: isLevelTok(v) ? 'The sequence’s level' : 'Worked out', title: isLevelTok(v) ? 'Played at the sequence’s measurement level' + (lvPick ? ', now ' + lvPick.label : '') + ': change the level and this follows' : 'Worked out when the step runs, from the project or a step before it' } : null;
      },
      // the measurement's own Generator level, in dBV, sets the analyzer's outputs, which play nothing in a step that runs with a
      // DAC (engine.needs_tone, settings.dac_own_reads): not shown where the step runs with one whatever the other steps do
      // (recipes.not_used). A value that a file states stays in the file, and no reset takes it out
      unused(g, k) { return (sure && m !== 'dac' && g === m && k === 'level') || filesChoose(g, k); },
      // (the analyzer's generator plays nothing in this step for certain: no figure is worked out from its level)
      silent: sure && m !== 'dac',
      // the block From project: how the bench is wired, what is on it and the analyzer's rate, which no control here sets, and
      // where the signal comes from
      projectFacts() {
        const out = [], add = (g, k, value) => { if (!stated(g, k)) { const by = setBy(g, k) || (g === 'path' ? earlier(c, i, g, k) : null); out.push({ key: g + '.' + k, label: (sch(g)[k] || {}).label || k, value: none ? 'Set in the project' : value + (by ? ' (set by step ' + (by.step + 1) + ')' : '') }); } };
        const w = QA.wiring(SS.path), s = P.session, d = SS.dac || {}, e = SD.dac || {};
        // (the Stepped frequency sweep's own source has a row in the step while the project's is the analyzer)
        if (m !== 'dac' && (QA.DAC_ONLY.indexOf(m) >= 0 || (QA.DAC_CAPABLE.indexOf(m) >= 0 && (dac || m !== 'tvf')))) add('dac', 'source', QA.termChoice('dac', 'source', d.source));
        if (dac && m !== 'dac' && e.source === 'Test files') add('dac', 'player', QA.termChoice('dac', 'player', e.player));
        // (in a DAC check step too: its cards have a pulldown for the source and one for the player, and none for this)
        if (dac && e.source === 'Test files' && e.player === 'I play them' && e.conversion&& e.conversion !== 'None') add('dac', 'conversion', QA.termChoice('dac', 'conversion', e.conversion));
        if (dac && QA.isDigital(SD) && QA.playbackNow(SD)) add('dac', 'device', QA.playbackNow(SD));
        if (dac) add('dac', 'formats', d.formats || 'None');
        add('path', 'mode', SS.path.mode === 'Mixed' ? 'Mixed: outputs ' + w.out + ', inputs ' + w.in : QA.termChoice('path', 'mode', SS.path.mode));
        if (!sure && ['noise', 'pop'].indexOf(m) < 0) add('path', 'chan', QA.termChoice('path', 'chan', SS.path.chan));
        if (!sure && +SS.path.pad > 0) add('path', 'pad', shownAs('path', 'pad', +SS.path.pad));
        ['extL', 'extR'].forEach((k) => { if (+SS.path[k]) add('path', k, shownAs('path', k, +SS.path[k])); });
        if (!sure) add('analyzer', 'rate', QA.hzShort(+P.analyzer.rate));
        add('session', 'dut', QA.termChoice('session', 'dut', s.dut) + (s.dut !== 'none' && s.device ? ' · ' + s.device : ''));
        return out;
      },
      // what the step's file sets that no card here shows (drawn: the settings that one does)
      also(drawn) {                                    // (nor DSD transport, where the files' player chooses it)
        const list = [];
        Object.keys(own).forEach((g) => { if (isTok(own[g])) Object.keys(own[g]).forEach((k) => { if (!drawn[g + '.' + k] && !(g === m && neverSet(g, k)) && !filesChoose(g, k)) list.push(((sch(g)[k] || {}).label || k) + ' ' + shownAs(g, k, own[g][k])); }); });
        return list.length ? 'Also set by this step, saved as it came: ' + list.join(', ') + '.' : '';
      },
      token(g, k) {
        if (!stated(g, k) || !isTok(own[g][k])) return null;
        const v = own[g][k], w = cs && cs.tokens && cs.tokens[g] ? cs.tokens[g][k] : '';
        // the levels couldn't be bound (the check has no words at a level): the reason is the recipe's problem, in its words
        const unbound = !!c.check && !c.check.text, prob = c.check && (c.check.problem || (c.check.problems || [])[0]);
        const pv = cs && cs.preview && cs.preview[g] ? cs.preview[g][k] : null;
        const why = unbound ? (prob ? 'not worked out until the sequence’s problem is put right: ' + String(prob.message).replace(/[.\s]+$/, '') : 'not worked out until the sequence’s problem is put right')
          : cs && cs.why && cs.why[g] ? cs.why[g][k] : '';
        return { typing: !!c.typing[i + ':' + g + '.' + k], words: w || (isLevelTok(v) ? 'the measurement level, in ' + v.level : 'worked out when the step runs'), preview: typeof pv === 'number' ? pv : null, why: why || '' };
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
  // A change of a step's settings, and the step's own limit with it: a Noise & hum step is checked on a noise level in dBV
  // or on an SNR in dB, by its Noise limit metric, and a number set for one would mean something else for the other. It
  // goes, whichever way the metric changed (by hand, Reset, Reset step, Reset all), and the line under the presets says
  // so; a preset's load is answered by the app the same way.
  const LIMIT_OF = { dB: ['an SNR in dB', 'SNR, in dB'], dBV: ['a noise level in dBV', 'noise level, in dBV'] };
  const limitOf = (st) => (st.meas === 'noise' && [undefined, null, 'Level'].indexOf(((st.settings || {}).noise || {}).grade) < 0 ? 'dB' : 'dBV');
  const regraded = (c, st, change) => {
    const was = limitOf(st);
    change();
    const now = limitOf(st);
    if (was === now || typeof st.limit !== 'number') return;
    st.limit = null;
    c.said.set(st, { text: 'The step’s limit was removed because it was ' + LIMIT_OF[was][0] + '. The step is now graded on ' + LIMIT_OF[now][1] + '.' });
  };
  // A value of the open step's measurement, from its panels: coerced as the app's schema has it. A step
  // states only what differs from the app's defaults, and what it sets of the project's own.
  C.write = (i, g, k, raw, el) => {
    const c = cur(), step = stepOf(i), f = sch(g)[k];
    if (!c || !step || !f) return;
    const key = i + ':' + g + '.' + k;
    const refuse = (text) => { c.fieldErr[key] = { text, typed: String(raw) }; QA.render(); };
    // the pulldown of a setting of the project's: its first entry takes the project's value again; Other value opens the field
    // that a value is typed in, and states nothing yet (chosen from a pulldown alone: what is typed is never read as one of them)
    const chosen = !!el && el.tagName === 'SELECT';
    if (chosen && raw === QA.CR_PROJECT) { delete c.fieldErr[key]; delete c.typing[key]; if (unsetOne(c, step, g, k)) C.changed(); else QA.render(); return; }
    if (chosen && raw === QA.CR_OTHER) { c.typing[key] = true; QA.render(); focus('#creator input[data-set="' + g + '.' + k + '"]'); return; }
    // (that field left empty: the step takes the project's value still, and the pulldown says so; the field that Make it a plain value
    // opened: the value is still worked out when the step runs)
    const was = ((step.settings || {})[g] || {})[k];
    if (!chosen && (f.type === 'number' || f.type === 'text') && String(raw).trim() === '' && ((projectOwn(g, k) && was === undefined) || (c.typing[key] && isTok(was)))) { delete c.fieldErr[key]; delete c.typing[key]; QA.render(); return; }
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
    delete c.typing[key];
    if (neverSet(g, k)) return;
    const own = step.settings || (step.settings = {}), grp = own[g] || (own[g] = {});
    // (stated unless it is the default that the step has without it: the app's own, where nothing makes that another one)
    const now = defaultIn(g, k, C.merged(c, +i)[g]);
    regraded(c, step, () => { if ((g === step.meas || g === 'dac') && same(v, f.default) && same(v, now) && !projectOwn(g, k)) { delete grp[k]; c.wants.push({ st: step, meas: step.meas, g, k, v }); } else grp[k] = v; });
    tidy(own, g);
    C.changed();
  };
  // The field that Other value or Make it a plain value opened, left with nothing in it: as it was (main.js, as the keyboard leaves it)
  C.leave = (i, g, k, raw) => { const c = cur(), v = (((stepOf(i) || {}).settings || {})[g] || {})[k]; if (c && c.typing[i + ':' + g + '.' + k] && String(raw).trim() === '' && (v === undefined || isTok(v))) { delete c.fieldErr[i + ':' + g + '.' + k]; delete c.typing[i + ':' + g + '.' + k]; QA.render(); } };
  // whether the step itself states this value of a setting (one it takes from the project or from the app's defaults, it only shows)
  C.states = (i, gk, v) => { const [g, k] = gk.split('.'), st = stepOf(i), own = st && (st.settings || {})[g]; return has(own, k) && !isTok(own[k]) && String(own[k]) === String(v); };
  // A field of the step itself: its name, measurement, load, what it asks and notes down, its limit
  C.stepField = (i, k, raw) => {
    const c = cur(), st = stepOf(i);
    if (!c || !st) return;
    const key = i + ':' + k, txt = String(raw);
    // (what is emptied by hand stays in view: the box, or the bar, never closes under the field)
    if (BEFORE.indexOf(k) >= 0 && c.before.get(st) === undefined) c.before.set(st, true);
    if (k === 'limit' || k === 'onFail') c.limits.set(st, true);
    if (k === 'graded' && raw === 'no') { c.limits.delete(st); delete c.fieldErr[i + ':limit']; focus('#creator [data-act="creator-limit-add"]'); }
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
      if (!(k === 'limit' && x === null && st.limit === false)) st[k] = x;      // (no figure in the bar of a step that is never graded: it stays so)
      if (k === 'load') C.sayChoices(c);                                   // the choices' words name the load their steps run into
    } else if (k === 'graded') st.limit = raw === 'no' ? false : null;
    else if (k === 'meas') {
      if (raw === st.meas || QA.MEAS.indexOf(raw) < 0) return;
      if (st.settings) delete st.settings[st.meas];
      st.meas = raw;
      delete st.preset;
      c.said.delete(st);
      if (!sch('limits')[raw] || st.limit !== false) st.limit = null;
      Object.keys(c.fieldErr).forEach((x) => { if (x.indexOf(i + ':') === 0) delete c.fieldErr[x]; });
    } else if (k === 'preset') { C.loadPreset(i, txt); return; } else if (k === 'onFail') st.onFail = raw === 'stop' ? 'stop' : 'continue';
    else if (k === 'askAfterPrevious') { if (raw === 'yes') st.askAfterPrevious = true; else delete st.askAfterPrevious; }
    else if (k === 'usesPrevious') { if (raw === 'yes') st.usesPrevious = true; else delete st.usesPrevious; }
    else if (k === 'bench') { if (raw === 'swap' || raw === 'swapBack') st.bench = raw; else delete st.bench; }
    else if (k === 'series') { if (raw === 'first' || raw === 'last') st.series = raw; else delete st.series; }
    else if (k === 'name' || k === 'ask' || k === 'note') {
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
  // (never above the figure that its row shows, which is rounded)
  const plainOf = (c, i, g, k) => {
    const p = C.checked() ? preview(c, i, g, k) : undefined;
    if (typeof p === 'number' && isFinite(p)) return { v: Math.min(p, QA.crShown(p)), missed: '' };
    const st = c.draft.steps[i], f = sch(g)[k], S = C.merged(c, i);
    const v = S[g] && S[g][k] !== undefined && !isTok(S[g][k]) ? clone(S[g][k]) : f ? clone(f.default) : 0;
    return { v, missed: 'Step ' + (i + 1) + ', ' + ((f && f.label) || k) + ', couldn’t be worked out from the project’s settings. It is now ' + show(v) + (f && f.unit ? ' ' + f.unit : '') + ', the app’s default' };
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
    c.typing = {};
    C.changed();
  };
  C.stepDup = (i) => {
    const c = cur(), s = c && c.draft.steps;
    if (!s || !s[+i]) return;
    if (s.length >= MAX_STEPS) { QA.toast('A sequence holds ' + MAX_STEPS + ' steps at most.'); return; }
    s.splice(+i + 1, 0, clone(s[+i]));
    c.open = +i + 1;
    c.fieldErr = {};
    c.typing = {};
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
    c.typing = {};
    C.changed();
  };
  C.stepOpen = (i) => { const c = cur(); if (c && c.draft.steps[+i]) { c.open = +i; QA.render(); } };
  // Reset step: every setting that the step's cards show goes back to what the step has without its own (the values that follow
  // the level, or are worked out at run time, stay), the DAC's among them, and nothing that they do not show; an entry that wasn't
  // taken goes with its setting, and so does one half typed
  C.stepDefaults = (i) => {
    const c = cur(), st = stepOf(i);
    if (!st) return;
    const own = st.settings || (st.settings = {}), ctx = C.ctx(c, +i);
    QA.panels(st.meas, { creator: ctx });                              // (drawn for what it shows: ctx.drawn)
    dropTyped(() => true);
    c.said.delete(st);
    regraded(c, st, () => Object.keys(own).forEach((g) => { if (isTok(own[g])) Object.keys(own[g]).forEach((k) => { if (!isTok(own[g][k]) && ctx.drawn[g + '.' + k]) delete own[g][k]; }); }));
    Object.keys(own).forEach((g) => tidy(own, g));
    [c.fieldErr, c.typing].forEach((x) => Object.keys(x).forEach((y) => { if (y.indexOf(+i + ':') === 0 && y.indexOf('.') > 0) delete x[y]; }));
    C.changed();
  };
  // What is half typed in a setting's field as that setting is reset: put back as it was drawn and left, so that it is not
  // written after the reset (of: which settings, by group.key)
  const dropTyped = (of) => {
    const el = document.activeElement;
    if (!el || !el.dataset || !el.dataset.set || el.tagName !== 'INPUT' || !el.closest || !el.closest('#creator [data-creator-step]') || !of(el.dataset.set)) return;
    el.value = el.defaultValue;
    QA.S.typed = null;
    el.blur();
  };
  // (the presets' pulldown, drawn the same after a load as before it, would keep the name chosen)
  const emptyPresets = () => { const el = document.querySelector('#creator select[data-cs="preset"]'); if (el) el.value = ''; };
  // A preset loaded into the step: its values in place of every setting the step had of its measurement, the ones that
  // follow the level included, worked out by the app (POST /recipes/load-preset). Nothing of the sequence names the
  // preset, so changing or deleting it later changes nothing here. The preset's limit is not loaded; the step's own is
  // removed where it would mean another reading, and the line under the pulldown says so. A step changed while the answer
  // was on its way stays as it is, and the line says that; of two presets chosen one after the other, the last is loaded.
  C.loadPreset = async (i, name) => {
    const c = cur(), st = stepOf(i);
    if (!st || !name) return;
    const sent = clone(st), mine = {};
    c.loading.set(st, mine);
    let r;
    try { r = await QA.post('/api/v1/recipes/load-preset', { step: sent, preset: name }); } catch (e) { QA.fail(e); QA.render(); return; }
    if (cur() !== c || c.draft.steps.indexOf(st) < 0 || c.loading.get(st) !== mine) return;
    if (!same(st, sent)) {
      c.said.set(st, { text: '“' + name + '” was not loaded, because you changed the step in the meantime.' });
      emptyPresets();
      QA.render();
      return;
    }
    i = c.draft.steps.indexOf(st);
    st.settings = r.step.settings || {};
    if (r.limitRemoved) st.limit = null;
    delete st.preset;
    Object.keys(c.fieldErr).forEach((x) => { if (x.indexOf(i + ':' + st.meas + '.') === 0) delete c.fieldErr[x]; });
    emptyPresets();
    c.said.set(st, { text: r.text });
    C.changed();
  };
  // One setting back to what the step has without it (its Reset or Use project, and Reset all)
  const unsetOne = (c, st, g, k) => {
    if (!st || !has((st.settings || {})[g], k)) return false;
    regraded(c, st, () => { delete st.settings[g][k]; });
    tidy(st.settings, g);
    return true;
  };
  // (with a hidden one that the app would refuse the default for: QA.resetGuard)
  C.unset = (i, g, k) => {
    const c = cur();
    if (!stepOf(i)) return;
    const G = C.merged(c, +i)[g], also = projectOwn(g, k) ? [] : QA.resetGuard(g, k, G, +QA.S.server.settings.analyzer.rate, defaultIn(g, k, G)).also || [];
    dropTyped((gk) => gk === g + '.' + k);
    if (!unsetOne(c, stepOf(i), g, k)) return;
    [k].concat(also).forEach((x) => { unsetOne(c, stepOf(i), g, x); delete c.fieldErr[i + ':' + g + '.' + x]; delete c.typing[i + ':' + g + '.' + x]; });
    C.changed();
  };
  // Reset all: every setting that Modified settings lists, in every step, and nothing that it does not list (an entry that
  // wasn't taken goes with its own setting alone). The editor has
  // no Undo, so a first click arms it and a second one does it; anything changed meanwhile disarms it (C.changed), and so does an
  // answer of the app that lists something else, as after a change of the project (runCheck).
  const resetOf = (c) => JSON.stringify((((c.check || {}).changes || {}).fromDefaults || []).map((e) => [e.step, e.group, e.key, e.main]));
  C.resetAll = () => {
    const c = cur();
    if (!c) return null;
    follow(c);
    return withAnswer(c, () => {
      const list = ((c.check || {}).changes || {}).fromDefaults || [];
      if (!list.length) return;
      if (!c.resetArm) {
        const mine = c.resetArm = { of: resetOf(c) };
        QA.render();
        setTimeout(() => { if (cur() === c && c.resetArm === mine) { c.resetArm = false; QA.render(); } }, 6000);
        return;
      }
      const steps = c.draft.steps;
      dropTyped((gk) => list.some((e) => e.step === c.open && e.group + '.' + e.key === gk));
      list.forEach((e) => {
        const st = steps[e.step];
        if (!st) return;
        if (e.key === 'marginal') delete st.marginal; else if (e.group === 'limits') st.limit = null; else unsetOne(c, st, e.group, e.key);
        delete c.fieldErr[e.step + ':' + (e.group === 'limits' ? 'limit' : e.group + '.' + e.key)];
        delete c.typing[e.step + ':' + e.group + '.' + e.key];
      });
      C.changed();
    });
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
  // Make it a plain value: the number it works out to now, the one its row shows, in its place; where that is not known before the
  // sequence runs, its field opens for the person's own, and nothing changes until one is typed
  C.plain = (i, g, k) => {
    const c = cur(), st = stepOf(i);
    if (!c || !st || !has((st.settings || {})[g], k)) return null;
    return withAnswer(c, () => {
      if (stepOf(i) !== st || !has((st.settings || {})[g], k)) return;
      const x = plainOf(c, +i, g, k);
      if (x.missed) { c.typing[i + ':' + g + '.' + k] = true; QA.render(); focus('#creator input[data-set="' + g + '.' + k + '"]'); return; }
      st.settings[g][k] = x.v;
      C.changed();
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
    // a sequence of an earlier version: what saving it changes is said once more, and saved only then
    if (C.missing(c).length) { QA.render(); return null; }
    if (C.older(c).length && !c.olderOk) { c.ask = { kind: 'older', asNew: !!asNew }; QA.render(); return null; }
    if (c.mode !== 'edit' || asNew) return post(c, 'refuse');
    try { return saved(c, await QA.put('/api/v1/recipes/' + c.id, C.body(c)), true); } catch (e) {
      if (e.code === 'builtin_recipe') c.ask = { kind: 'builtin' }; else c.err = (e && e.message) || String(e);
      QA.render();
      return null;
    }
  };
  C.olderSave = () => { const c = cur(); if (!c || !c.ask) return null; const asNew = c.ask.asNew; c.olderOk = true; return C.save(asNew); };
  C.olderBack = () => { const c = cur(); if (c) { c.ask = null; QA.render(); } };
  C.overwrite = () => { const c = cur(); return c ? post(c, 'replace') : null; };
  C.rename = () => { const c = cur(); if (!c) return; c.ask = null; QA.render(); focus('#crName', true); };
  // Import a recipe file: saved as yours, or, if its name is taken, opened in the creator with the same question
  C.importFile = async (path) => {
    try {
      // a file of an earlier version that saving would change, or whose preset is missing: opened, never saved unseen
      const seen = await QA.post('/api/v1/recipes/import', { path, save: false }), o = isOlder(asDraft(seen.recipe)) ? (await QA.post('/api/v1/recipes/check', { recipe: seen.recipe })).older : null;
      if (o && (o.changes.length || o.missing.length)) { C.openImport(seen.recipe, null, String(path).split('/').pop()); return { asked: 'older' }; }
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
    const o = (r.changes || []).map((x) => 'Step ' + (x.step + 1) + ' · ' + x.items.map((it) => it.text).join(', '));
    QA.toast('Saved ' + String(r.path).split('/').pop() + '.' + (o.length ? ' Changes in the file: ' + o.join('; ') + '.' : ''), o.length ? 15000 : 8000);
    return r;
  };
  QA.importRecipe = C.importFile;
  QA.exportRecipe = C.exportTo;

  // -- drawing ---------------------------------------------------------------------------------------------------------------------
  // A choice of the sequence's own: segmented buttons or a pulldown, by their number (panels.js QA.choice), under the same
  // rows as the settings'. attrs: the field a press or a change writes (main.js, creatorWrite)
  const pick = (lbl, attrs, name, value, list, under, fit) => {
    const C2 = QA.choice({ attrs, value, name, ck: attrs.replace(/data-|"/g, ''), options: list.map(([v, label]) => ({ v, label })) });
    return `<div class="cr-f" data-fit="${fit || C2.fit}"><span>${esc(lbl)}</span>${C2.html}${under || ''}</div>`;
  };
  // A row of a step's own (Before the step runs, Pass or fail, a rest), in the form of a setting's: its label with its (i) at
  // the left, the control at the right, and under it the explanation (the list of names' rows), the facts and a refusal
  // id: the control's; why: its row in the list of names; L: {fact, bad}; make: the control, given what describes it
  const field = (id, lbl, topic, why, fit, L, make) => {
    const P = L || {}, out = [], ids = [], put = (kind, text, x) => { [].concat(text || []).filter(Boolean).forEach((t, n) => { ids.push(id + x + (n || '')); out.push(QA.lineUnder(kind, t, id + x + (n || ''))); }); };
    if (QA.showWhy()) put('expl', (QA.terms.rows || {})[why], '-w');
    put('fact', P.fact, '-h'); put('bad', P.bad, '-b');
    const C2 = make(ids.length || P.unit ? ` aria-describedby="${[P.unit ? id + '-u' : ''].concat(ids).filter(Boolean).join(' ')}"` : '');
    return `<div class="row cr-f" data-fit="${C2.fit || fit}"><div class="row-label">${ownLabel(lbl, C2.fit ? '' : id)}${QA.infoBtn(topic, QA.about(lbl), { name: lbl })}</div>${C2.html}${out.join('')}</div>`;
  };
  // (a field has a label; a group of buttons or a pulldown of choices has its name itself, and words beside it)
  const ownLabel = (lbl, id) => (id ? `<label class="rl" for="${id}">${esc(lbl)}</label>` : `<span class="rl">${esc(lbl)}</span>`);
  const box = (id, attrs, value, unit, bad, more) => (said) => ({ html: `<span class="field${unit ? ' cr-short' : ''}${bad ? ' bad' : ''}"><input id="${id}"${unit ? ' class="num"' : ''} ${attrs} value="${esc(value)}" ${more || ''}${said} spellcheck="false">${unit ? `<span id="${id}-u">${esc(unit)}</span>` : ''}</span>` });
  const choose = (attrs, name, value, list) => (said) => QA.choice({ attrs, value, name, said, ck: attrs.replace(/data-|"/g, ''), options: list.map(([v, label]) => ({ v, label })) });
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
  // an explanation of the level's fields, a paragraph: shown while Show descriptions is on; a restriction, its cause and what the
  // program does by itself (levelFact): always
  const levelWhy = (html, tag) => (QA.showWhy() ? levelFact(html, tag) : '');
  const levelFact = (html, tag) => `<${tag || 'small'} class="cr-hint">${html}</${tag || 'small'}>`;
  const sideRow = (n, lv, c) => {
    const aside = ((((c && c.aside) || {})[n] || {}).list || []).map((x) => '“' + x.ch.label + '”');
    return pick('Level location', `data-cl="side" data-l="${esc(n)}"`, 'Level location', sideOf(lv), [['output', 'Device output'], ['input', 'Device input']],
      levelWhy(sideOf(lv) === 'output' ? 'The level out of the device, into its load.' : 'The level that the generator plays into the device.')
      + levelFact(sideOf(lv) === 'output' ? 'A quiet test tone measures the device’s gain first. The generator is then set to give this output level, but never above the Generator level limit. Enter the level in volts, dBV, watts or milliwatts.' : 'Enter the level in volts, millivolts or dBV. A power can’t be set at an input. To use a level from the device’s rating, set Level location to Device output.')
      + (sideOf(lv) !== 'output' && aside.length ? `<small class="cr-hint">Set aside while it is the input, and back when it is the output again: ${esc(aside.join(', '))}.</small>` : ''));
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
        return `<div class="cr-level">${nameRow}${sideRow(n, lv, c)}<label class="cr-f" data-fit="1"><span>${names.length > 1 ? 'Its level' : esc(lv.label)}</span><span class="cr-cfv">${entryBox(n, ch, 0)}</span>`
          + `<small class="cr-hint">Every step whose level setting is tagged The sequence’s level plays at it${u ? '; the card and the steps’ names say “' + esc(ch.label) + '”' : ': ' + esc(choiceWords(ch, L)) + ((worked[n] || {})[ch.id] ? ': ' + esc(/^needs/.test(worked[n][ch.id]) ? worked[n][ch.id] : worked[n][ch.id] + ' on this project') : '')}.</small></label>`
          + `<div class="cr-row"><button type="button" class="linkish" data-act="creator-level-menu" data-l="${esc(n)}" title="Let the person running the sequence choose the level from a pulldown of entries on its card">Add level choices</button>`
          + `<button type="button" class="cr-x" data-act="creator-level-del" data-l="${esc(n)}" title="Take the level away: each value that follows it keeps what it is, as a plain value" aria-label="Take the level ${esc(lv.label)} away">×</button></div></div>`;
      }
      const rows = entries.map((ch, j) => {
        const u = unitOf(ch), w = ((worked[n] || {})[ch.id]);
        const words = (u ? 'Listed as “' + ch.label + '”' : choiceWords(ch, L) + (w ? ': ' + (/^needs/.test(w) ? w : w + ' on this project') : '')) + '; a step’s name then reads “at ' + nameWords(ch, w, L, picks) + '”.';
        return `<div class="cr-choice"><input type="radio" name="crdef-${esc(n)}" data-cc="default" data-l="${esc(n)}" data-j="${j}" ${lv.default === ch.id ? 'checked' : ''} aria-label="The pulldown starts on: ${esc(ch.label)}" title="The pulldown starts on this entry">`
          + `<div class="cr-cfs"><label class="cr-cf${u ? '' : ' wide'}"><span>${u ? 'The level' : 'Worked out when it runs'}</span><span class="cr-cfv">${entryBox(n, ch, j)}</span></label><small class="cr-hint cr-cf-words">${esc(words)}</small></div>`
          + `<button type="button" class="cr-x" data-act="creator-choice-del" data-l="${esc(n)}" data-j="${j}" ${entries.length > 1 ? '' : 'disabled'} title="Take this entry out of the pulldown" aria-label="Take the entry ${esc(ch.label)} out">×</button></div>`;
      }).join('');
      const preview = `<label class="cr-f cr-preview" data-fit="wide"><span>On the card</span><span class="cr-card"><span class="muted">${esc(lv.label)}</span><select disabled aria-label="The pulldown as the card shows it">${entries.map((ch) => opt(ch.id, QA.entryLabel('', n, ch, worked), ch.id === lv.default)).join('')}${lv.custom ? opt('*own', 'Your own', false) : ''}</select></span></label>`;
      return `<div class="cr-level">${levelWhy('This sequence offers a pulldown of levels: the person running it chooses an entry from it on its card, and every step whose level setting is tagged The sequence’s level plays at the entry chosen.', 'p')}`
        + `<div class="cr-row"><span class="cr-pid num" title="In a step’s name or instruction, {${esc(n)}} reads as the entry chosen">{${esc(n)}}</span><span class="field grow"><input data-cl="label" data-l="${esc(n)}" value="${esc(lv.label)}" placeholder="The pulldown’s name on the card" aria-label="The pulldown’s name on the card" spellcheck="false"></span>`
        + `<button type="button" class="cr-x" data-act="creator-level-del" data-l="${esc(n)}" title="Take the level away: each value that follows it keeps what it is at the entry shown, as a plain value, and {${esc(n)}} reads as that entry’s words" aria-label="Take the level ${esc(lv.label)} away">×</button></div>`
        + sideRow(n, lv, c)
        + preview
        + `<div class="cr-ch"><b>Level entries</b>${levelWhy('Each entry is one level; the dot marks the one the pulldown starts on.', 'span')}</div>`
        + `<div class="cr-choices">${rows}</div>`
        + `<div class="cr-row"><button type="button" class="tool" data-act="creator-choice-add" data-l="${esc(n)}" title="One more entry in the pulldown">Add an entry</button></div>`
        + (entries.length > 1 ? pick(QA.everyWords(lv.label, entries.length), `data-cl="every" data-l="${esc(n)}"`, QA.everyWords(lv.label, entries.length) + ': whether the card starts with it ticked', c.draft.every === n ? 'yes' : 'no',
          [['no', 'No'], ['yes', 'Yes']], levelWhy(`No: the entry chosen from the card’s pulldown is the one level a run plays at. Yes: the card starts with ${esc(QA.everyWords(lv.label, entries.length))} ticked, and the sequence runs once at each entry above, from the lowest level to the highest, as one job.`)
            + levelFact('Each round is saved as a run of its own. Steps that don’t follow the level run once. If two entries give the same level in a project, they run as one round and the card counts them once. If you clear the tick on the card, it stays off in that project until you tick it again.'), 'wide') : '')
        + pick('“Your own” entry', `data-cl="custom" data-l="${esc(n)}"`, 'Whether the pulldown ends with Your own, and the unit a level is typed in', lv.custom || '',
          [['', 'No']].concat(unitsFor(lv).map((x) => [x, 'Yes, typed in ' + x])))
        + pick('Preview entry', `data-creator="pick" data-l="${esc(n)}"`, 'Preview entry, ' + lv.label, picks[n], entries.map((ch) => [ch.id, QA.entryLabel('', n, ch, worked)]), levelFact('Changes what this window shows, not the sequence.')) + '</div>';
    }).join('');
    const follow = names.length > 1 ? pick('Default sequence level', 'data-creator="follow"', 'The default sequence level', c.follow || (names.indexOf('level') >= 0 ? 'level' : names[0]),
      names.map((n) => { const d = (L[n].choices || []).find((ch) => ch.id === L[n].default) || (L[n].choices || [])[0]; return [n, (d ? d.label : '?') + ' · ' + L[n].label]; }), levelWhy('The level a step’s Use the sequence’s level binds to; a step can be switched to another afterwards.')) : '';
    return `<section class="cr-sec"><div class="cr-h"><b>Measurement level</b>${QA.infoBtn('recipe_level', 'About the level a sequence runs at')}</div>`
      + (names.length ? blocks + follow : '<p class="cr-note">None: every step plays the level set in its own settings. Set one here, then press Use the sequence’s level beside a step’s level setting, and that step plays at it.</p>')
      + (!names.length ? `<div class="cr-row"><button type="button" class="tool" data-act="creator-level-add">Set a level</button></div>`
        : `<div class="cr-row"><button type="button" class="tool" data-act="creator-level-add" ${names.length >= 4 ? 'disabled' : ''}>${names.length > 1 ? 'Add another level' : 'Add a second level'}</button></div>`
          + levelWhy(`A second level is a separate level with a name of its own, set separately and shown as its own pulldown on the card when it has more than one entry. Each step says which level it uses, so one sequence can run some steps at one level and the rest at another: the built-in SBAF headphone set plays eight steps at its level into 330 Ω and eight at its level into 33 Ω.`, 'p') + levelFact('A second level does not run the sequence again: each step plays at one level.', 'p'))
      + '</section>';
  };
  C.levelMenu = (l) => { const c = cur(); if (c) { c.menuOpen[l] = true; QA.render(); } };
  const stepWords = (c, i) => {
    const s = c.draft.steps[i], t = C.checked() && c.check.text && c.check.text.steps ? c.check.text.steps[i] : null;
    return (t && t.name) || s.name || title(s.meas);
  };
  // The lists of the Changes panel and of the notices over the editor (0.57.0, the owner's form): one heading per step,
  // "Step 1 · Level & distortion" with the step's own name after it, and under it a bullet per setting, "Averages: 4
  // (Default: 1)", what it stands against in the muted colour. The words are the app's (summary_row in recipes.py).
  const headWords = (i, meas, name) => 'Step ' + (i + 1) + ' · ' + title(meas) + (name && name !== title(meas) ? ' · ' + name : '');
  const stepHead = (c, i) => headWords(i, c.draft.steps[i].meas, stepWords(c, i));
  const chgWords = (e) => { const t = String(e.main), j = t.indexOf(': '); return (j < 0 ? esc(t) : esc(t.slice(0, j + 2)) + `<span class="num">${esc(t.slice(j + 2))}</span>`) + (e.aside ? ` <span class="muted num">(${esc(e.aside)})</span>` : ''); };
  const chgLine = (i, e) => (i === null ? `<li class="cr-chg-line">${chgWords(e)}</li>` : `<li><button type="button" class="cr-chg-line" data-act="creator-step-open" data-i="${i}">${chgWords(e)}</button></li>`);
  const chgGroup = (head, rows) => `<div class="cr-chg"><div class="cr-chg-h">${esc(head)}</div><ul class="cr-chg-rows">${rows.join('')}</ul></div>`;
  const changesHtml = (c) => {
    const ch = c.check && c.check.changes, n = ch && ch.counts ? ch.counts : {};
    const btn = (v, text, k) => `<button type="button" class="cr-sumbtn${c.summary === v ? ' on' : ''}" data-act="creator-summary" data-v="${v}" aria-pressed="${c.summary === v}">${esc(text)} <span class="num">(${n[k] === undefined || n[k] === null ? '…' : n[k]})</span></button>`;
    let body = '';
    if (!ch) body = `<p class="cr-note">${c.checkErr ? 'Not worked out: the app couldn’t check the sequence.' : 'Working it out…'}</p>`;
    else if (c.summary === 'original' && c.original) {
      const fo = ch.fromOriginal || { recipe: [], steps: [] };
      const rec = (fo.recipe || []).map((e) => chgLine(null, e));
      const steps = (fo.steps || []).map((e) => (e.change === 'added' ? chgGroup(stepHead(c, e.step), [chgLine(e.step, { main: 'Added' })])
        : e.change === 'removed' ? chgGroup(headWords(e.was, e.meas, e.name), [chgLine(null, { main: 'Removed', aside: 'Was in “' + c.originalName + '”' })])
          : chgGroup(stepHead(c, e.step), (e.fields || []).map((f) => chgLine(e.step, f))))).join('');
      body = rec.length || steps ? (rec.length ? chgGroup('The sequence', rec) : '') + steps : '<p class="cr-note">No changes.</p>';
    } else {
      const by = {};
      (ch.fromDefaults || []).forEach((e) => { (by[e.step] = by[e.step] || []).push(e); });
      const keys = Object.keys(by).map(Number).sort((a, b) => a - b);
      body = keys.length ? keys.map((i) => (c.draft.steps[i] ? chgGroup(stepHead(c, i), by[i].map((e) => chgLine(i, e))) : '')).join('') : '<p class="cr-note">No modified settings.</p>';
    }
    return `<section class="cr-sec"><div class="cr-h"><b>Changes</b>${QA.infoBtn('recipe_changes', 'About the change summary')}</div>`
      + `<div class="cr-sumbtns"><div class="cr-sumrow${c.summary === 'defaults' ? ' on' : ''}">${btn('defaults', 'Modified settings', 'fromDefaults')}${n.fromDefaults ? `<button type="button" class="linkish cr-reset${c.resetArm ? ' danger' : ''}" data-act="creator-reset-all" aria-label="${c.resetArm ? 'Click again to reset all modified settings' : 'Reset all modified settings'}">${c.resetArm ? 'Click again to reset all' : 'Reset all'}</button>` : ''}</div>${c.original ? btn('original', 'Changed from “' + c.originalName + '”', 'fromOriginal') : ''}</div>${body}</section>`;
  };
  const sideHtml = (c) => {
    const d = c.draft, st = QA.S.server, chk = c.check, text = C.checked() && chk.text ? chk.text : null, hasLv = !!Object.keys(d.levels || {}).length;
    const topic = QA.S.ui.topic && QA.S.ui.topicIn === 'creator' && QA.topicBox ? QA.topicBox(QA.S.ui.topic) : '';
    const copy = c.mode === 'edit' ? '' : `<section class="cr-sec"><label class="cr-f" data-fit="wide"><span>Copy from</span><select data-creator="copyFrom" aria-label="Copy from a sequence">${opt('', 'Nothing: start from the defaults', !c.copyFrom)}${recipeOpts(c.copyFrom)}${opt('*file', 'From a file', false)}</select></label>`
      + `<div class="cr-row"><button type="button" class="tool" data-act="creator-from-file" title="A sequence file (.json): opened here, saved only when you save">From a file</button></div>`
      + (c.originalName ? `<p class="cr-note">${c.mode === 'import' ? 'From the file ' + esc(c.fileName) : 'A copy of “' + esc(c.originalName) + '”'}: nothing is saved until you save it.</p>` : '') + '</section>';
    const clash = chk && chk.clash && c.mode !== 'edit' ? (chk.clash.builtin ? 'A built-in sequence has this name: choose another.' : 'A sequence of yours already has this name, or its file name: saving asks whether to overwrite it.') : '';
    const nameNote = (chk && chk.id && c.mode !== 'edit' ? 'Its file: ' + chk.file + '.' : '') + (clash ? ' ' + clash : '');
    const dut = (d.session || {}).dut || '';
    const about = text && hasLv && text.about && text.about !== d.about ? `<p class="cr-note">At the level shown: ${esc(text.about)}</p>` : '';
    const steps = d.steps.map((s, i) => `<li><button type="button" class="cr-step${i === c.open ? ' on' : ''}" data-act="creator-step-open" data-i="${i}" aria-current="${i === c.open}"><span class="num muted">${i + 1}</span><span class="grow"><b>${esc(stepWords(c, i))}</b><small>${esc(title(s.meas))}${s.load ? ' · ' + esc(QA.ohms(s.load)) : ''}${s.ask ? ' · an instruction first' : ''}${s.note ? ' · asks for a reading' : ''}</small></span></button></li>`).join('');
    return `<div class="cr-side">${topic}${copy}`
      + `<section class="cr-sec"><label class="cr-f" data-fit="${QA.fitOf(QA.textPx('for example, My valve amplifier', 13.5) + 24)}"><span>Name</span><span class="field"><input id="crName" data-creator="name" data-live value="${esc(d.name)}" placeholder="for example, My valve amplifier" maxlength="80" aria-label="The sequence’s name" autocomplete="off" spellcheck="false"></span></label>`
      + (nameNote ? `<p class="cr-note">${esc(nameNote)}</p>` : '')
      + `<label class="cr-f" data-fit="wide"><span>About</span><textarea id="crAbout" data-creator="about" data-live maxlength="1000" placeholder="What it measures, and for what kind of device" aria-label="What the sequence is about">\n${esc(d.about)}</textarea></label>${about}`
      + `<label class="cr-f" data-fit="wide"><span>Needs</span><textarea id="crNeeds" data-creator="needs" data-live maxlength="1000" placeholder="The loads and cables it asks for" aria-label="What the sequence needs">\n${esc(d.needs)}</textarea></label>`
      + `<label class="cr-f" data-fit="wide"><span>Before it starts</span><textarea id="crBefore" data-creator="before" data-live maxlength="1000" placeholder="What to set or know first, such as a warm-up or the volume. Shown with a Done tick when you press Run" aria-label="What to set or know before it starts">\n${esc(d.before || '')}</textarea></label>`
      + pick('Runs with', 'data-creator="dut"', 'What the sequence runs with', dut, [['device', 'A device'], ['none', 'Cables only'], ['', 'Either']]) + '</section>'
      + levelsHtml(c)
      + `<section class="cr-sec"><div class="cr-h"><b>Steps</b><span class="muted num">${d.steps.length} of ${MAX_STEPS} at most</span>${QA.infoBtn('recipe_step', 'About a sequence’s steps')}</div><ol class="cr-steps">${steps}</ol>`
      + `<div class="cr-row"><select data-creator="addMeas" aria-label="The measurement of the step to add">${QA.MEAS.filter((x) => x !== 'imp').map((x) => opt(x, title(x), x === c.addMeas)).join('')}${opt('rest', 'Timed rest', c.addMeas === 'rest')}</select><button type="button" class="tool" data-act="creator-step-add" ${d.steps.length >= MAX_STEPS ? 'disabled' : ''}>Add a step</button></div></section>`
      + changesHtml(c) + '</div>';
  };
  // The head of a step, one row: which it is, its measurement, its name, and what is done with it
  const stepHeadRow = (c, i) => {
    const d = c.draft, s = d.steps[i], m = s.meas, n = d.steps.length;
    return `<div class="cr-stephead"><b class="num cr-stepno">Step ${i + 1} of ${n}</b>`
      + (m === 'rest' ? '<b class="cr-stepkind">Timed rest</b>' : `<select data-cs="meas" data-i="${i}" aria-label="The step’s measurement">${QA.MEAS.filter((x) => x !== 'imp').map((x) => opt(x, title(x), x === m)).join('')}</select>`)
      + `<span class="field"><input id="crStepName" data-cs="name" data-i="${i}" data-live value="${esc(s.name || '')}" placeholder="${esc(m === 'rest' ? 'Rest, the outputs silent' : title(m))}" maxlength="80" aria-label="The step’s name" spellcheck="false"></span>`
      + `<button type="button" class="tool" data-act="creator-step-move" data-i="${i}" data-d="-1" ${i ? '' : 'disabled'} title="Earlier" aria-label="Move the step earlier">↑</button>`
      + `<button type="button" class="tool" data-act="creator-step-move" data-i="${i}" data-d="1" ${i < n - 1 ? '' : 'disabled'} title="Later" aria-label="Move the step later">↓</button>`
      + `<button type="button" class="tool" data-act="creator-step-dup" data-i="${i}" title="The same step again, to change" ${n >= MAX_STEPS ? 'disabled' : ''}>Duplicate</button>`
      + `<button type="button" class="tool" data-act="creator-step-del" data-i="${i}" ${n > 1 ? '' : 'disabled'}>Remove</button></div>`;
  };
  // (0.52.0) a timed rest: its name and how long it waits, the outputs silent, before the step after it
  const restHtml = (c) => {
    const i = c.open, s = c.draft.steps[i], fe = c.fieldErr[i + ':seconds'];
    return `<div class="cr-main">${stepHeadRow(c, i)}<section class="cr-box">`
      + field('crSeconds', 'Length', 'step_rest', 'stepRest', 1, { unit: 's', fact: ['From 5 to 3600 s', 'Runs right before the next step. Skipped if that step is turned off.'], bad: fe && fe.text }, box('crSeconds', `data-cs="seconds" data-i="${i}"`, fe ? fe.typed : String(s.seconds === undefined ? 120 : s.seconds), 's', fe, 'aria-label="How long the rest lasts"')) + '</section></div>';
  };
  // What the app's check says is wrong with a field of the step's own
  const saidWrong = (c, i, k) => { const p = C.checked() && c.check.problem; return p && p.step === i && p.field === k ? sentence(p.message) : ''; };
  // Before the step runs: what is changed and asked for on the bench. One line while it holds nothing; open while it holds
  // something, unless it was closed by hand; always open while something in it is wrong
  const BEFORE = ['load', 'ask', 'bench', 'askAfterPrevious', 'usesPrevious', 'note', 'series'];
  const loadOf = (s) => (s.load !== null && s.load !== undefined && s.load !== '');
  const heldBefore = (s) => [loadOf(s) ? QA.ohms(+s.load) + ' load' : '', String(s.ask || '').trim() ? 'instruction' : '', s.bench ? 'drawing' : '', String(s.note || '').trim() ? 'manual reading' : '', s.askAfterPrevious ? 'shown after the step before' : '',
    s.usesPrevious ? 'result of the step before' : '', s.series ? 'position at all levels' : ''].filter(Boolean);
  const beforeOpen = (c, i) => {
    const s = c.draft.steps[i], wrong = BEFORE.some((k) => c.fieldErr[i + ':' + k] || saidWrong(c, i, k)), by = c.before.get(s);
    return { wrong, open: wrong || (by === undefined ? heldBefore(s).length > 0 : by) };
  };
  C.toggleBefore = (i) => { const c = cur(), st = stepOf(i); if (!st) return; c.before.set(st, !beforeOpen(c, +i).open); QA.render(); };
  const beforeHtml = (c, i) => {
    // (wired: the wiring that the step's file sets, which no control here changes: said, as the sequence stops for it)
    const d = c.draft, s = d.steps[i], { wrong, open } = beforeOpen(c, i), path = (s.settings || {}).path || {}, wired = Object.keys(path), held = heldBefore(s).concat(wired.length ? ['wiring set by the step'] : []), fe = (k) => c.fieldErr[i + ':' + k], bad = (k) => (fe(k) ? fe(k).text : saidWrong(c, i, k));
    const head = `<div class="cr-h"><button type="button" class="cr-fold" data-act="creator-before" data-i="${i}" aria-expanded="${open}"${open ? '' : ' aria-describedby="crHeld"'}${wrong ? ' disabled' : ''}><span class="fold-mark" aria-hidden="true">${open ? '▾' : '▸'}</span><b>Before the step runs</b></button>`
      + (open ? '' : `<span class="cr-held" id="crHeld">· ${esc(held.length ? cap(held.join(', ')) : 'No bench changes')}</span>`) + QA.infoBtn('step_before', 'About what comes before the step', { name: 'Before the step runs' }) + '</div>';
    if (!open) return `<section class="cr-box cr-shut">${head}</section>`;
    const said = !!(s.ask || s.bench), rewired = !!wired.length || loadOf(s), levels = Object.keys(d.levels || {}).some((n) => ((d.levels[n] || {}).choices || []).length > 1);
    const follows = Object.keys(d.levels || {}).some((n) => refersTo(s, n));
    const rows = [
      !wired.length ? '' : field('crWired', 'Signal path', 'step_before', '', 1, { fact: 'Set by the step. The sequence pauses if the bench is wired differently.' }, () => ({ fit: 1, html: `<div class="text">${esc(wired.map((k) => ((sch('path')[k] || {}).label || k) + ' ' + shownAs('path', k, path[k])).join(', '))}</div>` })),
      field('crLoad', 'Load to connect', 'step_load', 'stepLoad', 1, { unit: 'Ω', bad: bad('load') }, box('crLoad', `data-cs="load" data-i="${i}"`, fe('load') ? fe('load').typed : loadOf(s) ? String(s.load) : '', 'Ω', bad('load'), 'placeholder="No change" aria-label="The load this step needs"')),
      field('crAsk', 'Instruction', 'step_ask', 'stepAsk', 'wide', { bad: bad('ask') }, (by) => ({ html: `<textarea id="crAsk" class="cr-asktext" rows="3" data-cs="ask" data-i="${i}" data-live placeholder="None" maxlength="300" aria-label="The instruction shown before the step"${by} spellcheck="false">\n${esc(s.ask || '')}</textarea>` })),
      // a cable swap is a step of its own: on a step that also changes the wiring or the load, not offered, and why
      !said ? '' : rewired ? field('crBench', 'Instruction drawing', 'step_bench', 'stepBench', 1, { fact: 'None: a cable swap is a step of its own. Put the wiring or load change in the step before it.', bad: bad('bench') }, () => ({ html: '' }))
        : field('crBench', 'Instruction drawing', 'step_bench', 'stepBench', 0, { bad: bad('bench') }, choose(`data-cs="bench" data-i="${i}"`, 'Instruction drawing', s.bench || '', [['', 'None'], ['swap', 'Input leads swapped'], ['swapBack', 'Input leads put back']])),
      i > 0 || s.askAfterPrevious ? field('crShown', 'Instruction shown', 'step_shown', 'stepShown', 0, { fact: s.askAfterPrevious ? 'Shown right after the step before, whichever step comes next' : '', bad: bad('askAfterPrevious') }, choose(`data-cs="askAfterPrevious" data-i="${i}"`, 'Instruction shown', s.askAfterPrevious ? 'yes' : 'no', [['no', 'Whenever the step runs'], ['yes', 'Only right after the step before']])) : '',
      i > 0 || s.usesPrevious ? field('crUses', 'Result of the step before', 'step_uses', 'stepUses', 0, { fact: s.usesPrevious ? 'Turned off or skipped with the step before, and run again together with it' : '', bad: bad('usesPrevious') }, choose(`data-cs="usesPrevious" data-i="${i}"`, 'Result of the step before', s.usesPrevious ? 'yes' : 'no', [['no', 'Not used'], ['yes', 'Used']])) : '',
      field('crNote', 'Manual reading', 'step_note', 'stepNote', 1, { bad: bad('note') }, box('crNote', `data-cs="note" data-i="${i}" data-live`, s.note || '', '', bad('note'), 'placeholder="None" maxlength="80" aria-label="What the step asks to have typed in, saved with its run"')),
      levels || s.series ? field('crSeries', 'Position in a run at all levels', 'step_series', 'stepSeries', 0, { fact: follows ? 'This step follows the level, so it runs in every round' : s.series ? '' : 'Runs once: in the first round, or after the last one if it changes the bench or drives the device to its limits', bad: bad('series') }, choose(`data-cs="series" data-i="${i}"`, 'Position in a run at all levels', s.series || '', [['', 'Automatic'], ['first', 'In the first round'], ['last', 'After the last round']])) : ''];
    return `<section class="cr-box">${head}${rows.join('')}</section>`;
  };
  // Pass or fail: a note beside the heading of the step's settings while the step has no limit of its own, with the link that adds
  // one; the bar while it has one, while it stops the sequence, or once it was asked for
  const limitUnitOf = (m, S) => { const lim = sch('limits')[m]; return !lim ? '' : m === 'noise' && S.noise && S.noise.grade && S.noise.grade !== 'Level' ? 'dB' : lim.unit; };
  const limitOpen = (c, i) => { const s = c.draft.steps[i]; return !!sch('limits')[s.meas] && (typeof s.limit === 'number' || !!c.fieldErr[i + ':limit'] || !!c.limits.get(s) || (s.limit !== false && s.onFail === 'stop')); };
  // Without a limit of its own a step is graded by the project's. Its figure is given only where the run is sure to use it (the
  // app's answer, projectLimit), in the unit that the limit has
  const limitWords = (x, unit) => String(x).replace(/^-/, '−') + ' ' + unit;
  // (opening the bar changes nothing: the step is as it was until a choice or a figure is made)
  C.limitAdd = (i) => {
    const c = cur(), st = stepOf(i);
    if (!st) return;
    c.limits.set(st, true);
    QA.render();
    focus('#crLimit');
  };
  const limitNote = (c, i) => {
    const s = c.draft.steps[i], m = s.meas;
    if (!sch('limits')[m]) return '<span class="cr-nolimit">No pass/fail limit for this measurement</span>';
    if (limitOpen(c, i)) return '';
    const pl = s.limit === false ? null : projectLimit(c, i), used = s.limit !== false && !(pl && (!pl.on || pl.applies === false));
    const words = s.limit === false ? 'Never graded' : !used ? (pl.on ? 'No pass/fail limit: the project’s limit has a different Noise limit metric' : 'No pass/fail limit: Limits is off in the project')
      : 'Project limit' + (pl && pl.value !== null ? ': ' + limitWords(pl.value, pl.unit) : '');
    return `<span class="cr-nolimit">${esc(words)} · <button type="button" class="linkish" data-act="creator-limit-add" data-i="${i}">${used ? 'Set a limit' : 'Add a limit'}</button></span>`;
  };
  const limitHtml = (c, i, S) => {
    if (!limitOpen(c, i)) return '';
    const s = c.draft.steps[i], m = s.meas, unit = limitUnitOf(m, S), fe = c.fieldErr[i + ':limit'], bad = fe ? fe.text : saidWrong(c, i, 'limit'), never = s.limit === false, own = typeof s.limit === 'number', pl = projectLimit(c, i);
    // (one that is not graded never stops the sequence, whatever On failure says)
    const not = !own && !never && !!pl && (!pl.on || pl.applies === false), stop = !never && s.onFail === 'stop', so = ', so this step is not graded' + (stop ? ' and never stops the sequence' : '');
    const by = own ? '' : never ? 'This step is never graded' : !pl ? 'The project’s limit is used while Limits is on in the project' : !pl.on ? 'Limits is off in the project' + so
      : pl.applies === false ? 'The project’s limit has a different Noise limit metric' + so : pl.value !== null ? 'The project’s limit is used: ' + limitWords(pl.value, pl.unit)
        : 'The project’s limit is used, unless another step of this measurement has set its own limit first';
    // (which way the figure is read: a fact, as it turns with the metric)
    const reads = never ? '' : (QA.terms.rows || {})[m === 'fr' ? 'stepWithin' : unit === 'dB' && m === 'noise' ? 'stepLeast' : 'stepMost'];
    const stops = stop && !not ? 'The sequence also stops if this step can’t be graded because the input clipped or there was no signal' : '';
    // (one row: each control with its label at its left; what holds for the limit under them)
    const cell = (id, lbl, topic, html, seg) => `<div class="cr-cell"><div class="row-label">${ownLabel(lbl, seg ? '' : id)}${QA.infoBtn(topic, QA.about(lbl), { name: lbl })}</div>${html}</div>`;
    const lines = [['fact', reads, '-w'], ['fact', by, '-h'], ['fact', stops, '-s'], ['bad', bad, '-b']].filter((x) => x[1]);
    const told = (of) => { const ids = lines.filter((x) => of.indexOf(x[2]) >= 0).map((x) => 'crLimit' + x[2]); return ids.length ? ` aria-describedby="${ids.join(' ')}"` : ''; };
    return `<section class="cr-box cr-limit cr-f"><div class="cr-cells"><b>Pass or fail</b>`
      + cell('crCheck', 'Limit check', 'step_limit', choose(`data-cs="graded" data-i="${i}"`, 'Limit check', never ? 'no' : 'yes', [['yes', 'On'], ['no', 'Off']])(told(['-h'])).html, true)
      + cell('crLimit', 'Limit', 'step_limit', box('crLimit', `data-cs="limit" data-i="${i}"`, fe ? fe.typed : own ? String(s.limit) : '', unit, bad, `placeholder="${never ? 'None' : 'The project’s'}" aria-label="The step’s limit"`)(` aria-describedby="${['-u'].concat(lines.filter((x) => x[2] !== '-s').map((x) => x[2])).map((x) => 'crLimit' + x).join(' ')}"`).html)
      + cell('crOnFail', 'On failure', 'step_onfail', choose(`data-cs="onFail" data-i="${i}"`, 'On failure', s.onFail === 'stop' ? 'stop' : 'continue', [['continue', 'Carry on'], ['stop', 'Stop the sequence']])(told(['-s', '-h'])).html, true)
      + `</div>${lines.map((x) => QA.lineUnder(x[0], x[1], 'crLimit' + x[2])).join('')}</section>`;
  };
  const stepHtml = (c) => {
    if (((c.draft.steps[c.open] || {}).meas) === 'rest') return restHtml(c);
    const d = c.draft, i = c.open, s = d.steps[i], m = s.meas, f = sch(m), ctx = C.ctx(c, i), S = ctx.S;
    const words = C.checked() && c.check.text && c.check.text.steps && c.check.text.steps[i] ? c.check.text.steps[i] : null;
    const presets = presetsOf(m).map((p) => p.name), said = c.said.get(s), loads = 'Load ' + title(m) + ' presets';
    let panels = '';
    try { panels = QA.panels(m, { creator: ctx }); } catch (e) { QA.report('creator', e); panels = `<p class="hint bad">${esc(title(m))}’s settings couldn’t be drawn: ${esc((e && e.message) || e)}</p>`; }
    // the head of the step's settings: how the step is judged, the switch, and every setting back at once; under it, the presets
    // (what loading one does, or why there is none to load: always said)
    const why = (QA.terms.rows || {})[presets.length ? 'stepPreset' : 'stepPresetNone'];
    const head = `<div class="cr-sethead"><h3>Measurement settings</h3>${QA.infoBtn('recipe_step', 'About a sequence’s steps')}${limitNote(c, i)}<span class="grow"></span>${QA.whySwitch()}`
      + `<button type="button" class="linkish" data-act="creator-step-defaults" data-i="${i}" title="Resets the step’s settings to the defaults. Values that follow the level or are worked out when the step runs do not change.">Reset step</button></div>`
      + (QA.showWhy() ? '<p class="cr-note">After a run, every page has the settings it had before.</p>' : '')
      + `<div class="cr-presets"><label for="crPreset">${esc(loads)}</label><select data-cs="preset" id="crPreset" data-i="${i}" aria-label="${esc(loads)}" aria-describedby="crPresetSays" ${presets.length ? '' : 'disabled'}>${opt('', presets.length ? 'Choose a preset' : 'No presets saved', true)}${presets.map((p) => opt(p, p, false)).join('')}</select>${why ? `<span class="hint fact" id="crPresetSays">${esc(why)}</span>` : ''}`
      + (s.preset ? `<button type="button" class="tool" data-act="creator-preset-drop" data-i="${i}">Continue without the preset</button><div class="hint bad" role="status">${esc(QA.signed('bad', 'The preset “' + s.preset + '” no longer exists. Load another preset, or choose Continue without the preset.'))}</div>`
        : said ? `<div class="hint fact" role="status">${esc(said.text)}</div>` : '') + '</div>';
    const by = ctx.either ? C.mayPlay(c, i).by.map((x) => x + 1) : [], n = by.length;
    return `<div class="cr-main">${stepHeadRow(c, i)}`
      + (n ? `<p class="cr-note cr-either">This step runs through the DAC or through the analyzer’s outputs. ${n > 1 ? 'Steps ' + by.slice(0, -1).join(', ') + ' and ' + by[n - 1] + ' set Signal source when they run.' : 'Step ' + by[0] + ' sets Signal source when it runs.'}</p>` : '')
      + (words && words.name && words.name !== s.name ? `<p class="cr-note">Named “${esc(words.name)}” in a run${Object.keys(d.levels || {}).length ? ', at the level shown' : ''}.</p>` : '')
      + beforeHtml(c, i) + head + limitHtml(c, i, S)
      + (f && Object.keys(f).length ? `<div class="cr-panels" data-creator-step="${i}">${panels}</div>` : '') + '</div>';
  };
  C.view = () => {
    const c = cur();
    if (!c) return '';
    follow(c);
    const st = QA.S.server, d = c.draft, chk = c.check, name = String(d.name || '').trim();
    if (c.open >= d.steps.length || c.open < 0) c.open = 0;
    const heading = c.mode === 'edit' ? 'Edit “' + (c.originalName || name) + '”' : c.mode === 'import' ? 'Import “' + (c.fileName || name || 'a sequence file') + '”' : 'Create a sequence';
    // its state, a word: never saved, or saved and changed since; and for a saved one the way to its file
    const badge = c.mode !== 'edit' ? ['Draft', 'Never saved'] : C.dirty(c) ? ['Unsaved', 'Changed since it was saved'] : null;
    const at = c.mode === 'edit' && st.recipeFolder ? String(st.recipeFolder).replace(/\/+$/, '') + '/' + c.id + '.json' : '';
    // Save waits for the app's answer on the draft as it is now; when the check itself failed, saving checks it again
    const answered = c.checkRev === c.rev, now = answered && !c.checkErr && !!chk, gone = C.missing(c), older = C.older(c);
    const goneWords = gone.length ? 'Missing preset' + (gone.length > 1 ? 's: steps ' + gone.slice(0, -1).map((x) => x.i + 1).join(', ') + ' and ' : ': step ') + (gone[gone.length - 1].i + 1) : '';
    const problem = now && !chk.ok ? (chk.problem ? chk.problem.message : (chk.problems || [])[0] ? (chk.problems[0].message) : '') : '';
    const block = !name ? 'Give the sequence a name first.' : gone.length ? goneWords : !answered ? 'Checking the sequence…' : problem ? 'Not saved as it stands: ' + sentence(problem) : '';
    const clash = c.mode === 'edit' && now && chk.clash ? (chk.clash.builtin ? '“' + name + '” is a built-in sequence’s name, and built-in sequences are read-only: choose another name.' : 'Another sequence of yours (' + chk.clash.file + ') is called that: choose another name.') : '';
    const why = block || clash;
    const head = `<div class="cr-top"><h2>${esc(heading)}</h2>${badge ? `<span class="cr-badge" title="${badge[1]}">${badge[0]}</span>` : ''}${QA.infoBtn('recipe_creator', 'About the sequence editor')}<span class="grow"></span>`
      + (at ? `<button type="button" class="linkish cr-reveal" data-act="reveal" data-path="${esc(at)}">Reveal in Finder</button>` : '')
      + `<button type="button" class="plain${c.cancelArm ? ' danger' : ''}" data-act="creator-close">${c.cancelArm ? 'Click again to discard changes' : 'Cancel'}</button>`
      + (c.mode === 'edit' ? `<button type="button" class="plain" data-act="creator-save" data-as="new" ${block ? 'disabled' : ''} title="${esc(block || 'Save it as another sequence of yours, under its name; this one stays as it was')}">Save as a new sequence</button>` : '')
      + `<span class="sr" id="crSaveSays">${esc(why || (c.mode === 'edit' ? 'Replaces the saved file.' : 'Saves it in the sequence folder.'))}</span><button type="button" class="primary" data-act="creator-save" aria-describedby="crSaveSays" ${why ? 'disabled' : ''} title="${esc(why || (c.mode === 'edit' ? 'Save it over ' + c.id + '.json' : 'Save it in the sequence folder: it is on Test sequences at once, and in the lists it fits'))}">Save the sequence</button></div>`;
    let ask = '';
    const olderN = older.reduce((n, x) => n + x.items.length, 0), olderHead = `<div class="cr-msg-h">Changes on saving <span class="num">(${olderN})</span></div>`;
    const olderList = older.map((x) => chgGroup(stepHead(c, x.i), x.items.map((it) => chgLine(x.i, it)))).join('');
    if (c.ask && c.ask.kind === 'older') {
      ask = `<div class="cr-ask" role="alertdialog" aria-label="Changes on saving"><div class="cr-older">${olderHead}${olderList}</div>`
        + '<button type="button" class="plain" data-act="creator-older-back">Go back</button><button type="button" class="primary" data-act="creator-older-save">Save the sequence</button></div>';
    } else if (c.ask) {
      const a = c.ask;
      const words = a.kind === 'builtin' ? '“' + name + '” is the name of a built-in sequence, which is read-only. Change the name.'
        : a.by === 'id' ? 'Your sequence “' + (a.name || '') + '” already uses the file name that this name would give. Change the name, or overwrite that sequence?'
          : a.by === 'file' ? 'A file in the sequence folder already has this name, but it could not be read (' + (a.error || 'it isn’t a sequence') + '). Change the name, or overwrite the file?'
            : 'You already have a sequence called “' + (a.name || name) + '”. Change the name, or overwrite that sequence?';
      ask = `<div class="cr-ask" role="alertdialog" aria-label="The name is taken"><p>${esc(words)}</p><button type="button" class="primary" data-act="creator-rename">Change the name</button>`
        + (a.kind === 'builtin' ? '' : '<button type="button" class="plain danger" data-act="creator-overwrite">Overwrite it</button>') + '</div>';
    }
    const msgs = [];
    if (c.err) msgs.push(`<div class="cr-msg bad">${esc(sentence(c.err))}</div>`);
    if (gone.length) msgs.push(`<div class="cr-msg cr-gone"><div class="cr-msg-h bad">Missing presets <span class="num">(${gone.length})</span></div><p>Open each step and load another preset, or choose Continue without the preset.</p>${gone.map((x) => chgGroup(stepHead(c, x.i), [chgLine(x.i, { main: 'Preset: ' + x.name, aside: 'Missing' })])).join('')}</div>`);
    if (older.length && !(c.ask && c.ask.kind === 'older')) msgs.push(`<div class="cr-msg cr-older">${olderHead}<p>This sequence is from an earlier version.</p>${olderList}</div>`);
    const presetGone = !!(chk && chk.problem && chk.problem.field === 'preset' && gone.length);       // (said above, for every step)
    if (chk && ((chk.problem && !presetGone) || (chk.problems || []).length)) {
      const items = (chk.problem && !presetGone ? [`<li>${esc(sentence(chk.problem.message))}</li>`] : []).concat((chk.problems || []).map((p) => `<li><button type="button" class="cr-chg-line" data-act="creator-step-open" data-i="${p.step}">Step ${p.step + 1}, ${esc(((sch(p.group)[p.key] || {}).label || p.key))}: ${esc(p.message)}</button></li>`));
      msgs.push(`<div class="cr-msg bad"><b>Not saved as it stands.</b><ul>${items.join('')}</ul></div>`);
    }
    if (c.checkErr) msgs.push(`<div class="cr-msg">The app couldn’t check the sequence as it stands (${esc(c.checkErr)}). Saving checks it again.</div>`);
    return `<div class="cr-sheet" role="dialog" aria-modal="true" aria-label="${esc(heading)}">${head}${ask}${msgs.join('')}<div class="cr-body">${sideHtml(c)}${stepHtml(c)}</div></div>`;
  };
})();
