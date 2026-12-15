// The test's wait for the window to be still (tests/browser_drive.mjs puts it in every page before the page's own
// scripts run). window.__settle(limit, fixed) resolves once nothing is left to come of what was asked: no request of
// the window's in flight (its long wait for the next state aside; a request counts as over only once the page has had
// two turns to act on its answer, so a request it then starts is seen), no timer of the window's due to fire within
// `fixed` ms of the wait's start (the fixed sleep it replaces: what that sleep stood for; a timer due later never was
// waited for), and the page the same in three frames running by a signature that sees its words (a hash of the text
// shown), the main column's scroll, the canvases' sizes and the number of drawing calls made on them. It resolves
// 'still' then. While a measurement runs or live readings stream (never still), it waits `fixed` ms, the sleep it
// replaces, and resolves 'busy'. If `limit` ms go by first it throws, saying what was still pending: a wait that ran
// out is a failure of the test, never passed over. It draws nothing itself (a caller that forced a draw on main still
// does). It changes nothing the window does: fetch, setTimeout, clearTimeout and the canvas's drawing calls are
// wrapped, counted and passed through. window.__settleState() says what is pending; window.__hold(pattern) and
// window.__release() hold the window's requests whose address matches, and say how many were held and let go.
(function () {
  if (window.__settle) return;
  const SHORT = 1000;                      // a timer longer than this is a countdown or a poll, not something to wait for
  // the one limit of a wait (0.29.0): long enough for a page still working on a computer busy with eight workers (a
  // readings request answered late, a draw put off); a caller passes 0 for it. A wait that runs out is still a failure
  const LIMIT = 30000;
  window.__SETTLE_LIMIT = LIMIT;
  let inflight = 0, held = null, heldCount = 0, released = 0, draws = 0;
  const releases = [];
  const pending = new Set();               // the addresses in flight, for saying what a wait that ran out waited on
  const timers = new Map();                // a short timer of the window's -> when it is due (Date.now() ms)
  const realFetch = window.fetch.bind(window);
  const realSet = window.setTimeout.bind(window), realClear = window.clearTimeout.bind(window);
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const waits = /\/api\/v1\/state\b/.test(url) && /[?&]after=/.test(url);     // the long wait for the next state
    if (waits) return realFetch(input, init);
    // (a request the test holds is sent only once it lets go: the page is read meanwhile, as it is drawn while that
    // answer has not come; it is not waited for)
    if (held && held.test(url)) {
      heldCount++;
      return new Promise((res) => releases.push(res)).then(() => { released++; return realFetch(input, init); });
    }
    inflight++;
    pending.add(url);
    let done = false;
    // (over once the page has had its turns: its own reading of the answer, then what it draws or asks for after it)
    const end = () => { if (!done) { done = true; realSet(() => realSet(() => { inflight--; pending.delete(url); }, 0), 0); } };
    try {
      return realFetch(input, init).then((r) => {
        const c = r.clone();
        c.arrayBuffer().then(end, end);
        return r;
      }, (e) => { end(); throw e; });
    } catch (e) { end(); throw e; }
  };
  window.setTimeout = function (fn, ms) {
    const args = Array.prototype.slice.call(arguments, 2);
    const d = ms === undefined || ms === null || Number.isNaN(Number(ms)) ? 0 : Number(ms);     // (no delay: at once)
    if (!(d <= SHORT) || typeof fn !== 'function') return realSet.apply(window, arguments);
    let id = 0;
    id = realSet(function () { timers.delete(id); return fn.apply(this, args); }, d);
    timers.set(id, Date.now() + d);
    return id;
  };
  window.clearTimeout = function (id) { timers.delete(id); return realClear(id); };
  // (the canvas's drawing calls counted: a graph drawn again at the same size is a change)
  if (window.CanvasRenderingContext2D) {
    const C = CanvasRenderingContext2D.prototype;
    ['fillText', 'strokeText', 'fill', 'stroke', 'fillRect', 'strokeRect', 'clearRect', 'drawImage', 'putImageData'].forEach((fn) => {
      const o = C[fn];
      if (typeof o === 'function') C[fn] = function () { draws++; return o.apply(this, arguments); };
    });
  }
  // (a frame, or 50 ms where none comes: a tab the shared browser keeps in the background may be given no frames)
  const frame = () => new Promise((r) => { let done = false; const go = () => { if (!done) { done = true; r(); } }; requestAnimationFrame(go); realSet(go, 50); });
  const tick = (ms) => new Promise((r) => realSet(r, ms));
  const hash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; };
  const look = () => {
    const b = document.body, m = document.getElementById('main');
    let canvas = '';
    document.querySelectorAll('canvas').forEach((c) => { canvas += c.width + 'x' + c.height + ';'; });
    return [b ? hash(b.innerText || '') : 0, b ? b.innerHTML.length : 0, document.querySelectorAll('*').length,
            m ? m.scrollTop + ',' + m.scrollLeft : '', canvas, draws].join('|');
  };
  const busy = () => {
    try {
      if (!window.QA || !QA.S) return false;
      const live = QA.S.live && QA.S.live.live && !QA.S.live.stopped;
      return !!((QA.jobActive && QA.S.server && QA.jobActive(QA.S.server.job)) || live);
    } catch (e) { return false; }
  };
  window.__settleState = () => ({ inflight, requests: Array.from(pending), timers: timers.size, draws, held: heldCount, released });
  window.__settle = async function (limit, fixed) {
    if (fixed !== undefined && busy()) { await tick(fixed); return 'busy'; }
    const lim = limit || LIMIT, end = Date.now() + lim, horizon = fixed === undefined ? Infinity : Date.now() + fixed;
    const due = () => { for (const t of timers.values()) if (t <= horizon) return true; return false; };
    let last = null, same = 0;
    for (;;) {
      await frame();
      if (Date.now() > end) {
        const st = window.__settleState();
        throw new Error('the window never came still in ' + lim + ' ms: ' + JSON.stringify(Object.assign(st, { due: due() })));
      }
      if (inflight > 0 || due()) { same = 0; last = null; await tick(5); continue; }
      const now = look();
      same = now === last ? same + 1 : 0;
      last = now;
      if (same >= 2) return 'still';
    }
  };
  window.__hold = (pattern) => { held = pattern; heldCount = 0; released = 0; };
  window.__release = () => { held = null; const n = releases.length; releases.splice(0).forEach((r) => r()); return n; };
})();
