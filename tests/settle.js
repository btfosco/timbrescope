// The test's wait for the window to be still (tests/browser_drive.mjs puts it in every page before the page's own
// scripts run): window.__settle(limit) resolves once nothing is left to come of what was asked — no request of the
// window's in flight (its long wait for the next state aside), no timer of the window's due to fire within `fixed` ms
// of the wait's start, the fixed sleep it replaces (a draw on its way, a debounce: what that sleep stood for; a timer due
// later never was waited for), and the page drawn the same in two frames running — or once `limit` ms have gone by (then
// it resolves false, and the caller goes on as the fixed sleep it replaces did). While a measurement runs (a job of the
// window's state active) the window is never still: then it waits `fixed` ms, the sleep it replaces, and resolves
// false. It changes nothing the window does: fetch, setTimeout and clearTimeout are wrapped, counted and passed through.
(function () {
  if (window.__settle) return;
  const SHORT = 1000;                      // a timer longer than this is a countdown or a poll, not something to wait for
  let inflight = 0, held = null;
  const releases = [];
  const timers = new Map();                // a short timer of the window's -> when it is due (Date.now() ms)
  const realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const waits = /\/api\/v1\/state\b/.test(url) && /[?&]after=/.test(url);     // the long wait for the next state
    if (waits) return realFetch(input, init);
    // (a request the test holds, window.__hold(pattern), is sent only once it lets go, window.__release(): the page
    // is read meanwhile, as it is drawn while that answer has not come; it is not waited for)
    if (held && held.test(url)) return new Promise((res) => releases.push(res)).then(() => realFetch(input, init));
    inflight++;
    let done = false;
    const end = () => { if (!done) { done = true; inflight--; } };
    try {
      return realFetch(input, init).then((r) => {
        // (the body read too: a reply's words arrive after its head)
        const c = r.clone();
        c.arrayBuffer().then(end, end);
        return r;
      }, (e) => { end(); throw e; });
    } catch (e) { end(); throw e; }
  };
  const realSet = window.setTimeout.bind(window), realClear = window.clearTimeout.bind(window);
  window.setTimeout = function (fn, ms) {
    const args = Array.prototype.slice.call(arguments, 2);
    if (!(Number(ms) <= SHORT) || typeof fn !== 'function') return realSet.apply(window, arguments);
    let id = 0;
    id = realSet(function () { timers.delete(id); return fn.apply(this, args); }, ms);
    timers.set(id, Date.now() + (Number(ms) || 0));
    return id;
  };
  window.clearTimeout = function (id) { timers.delete(id); return realClear(id); };
  // (a frame, or 50 ms where none comes: a tab the browser keeps in the background may be given no frames at all, and
  // a wait on one alone would never end)
  const frame = () => new Promise((r) => { let done = false; const go = () => { if (!done) { done = true; r(); } }; requestAnimationFrame(go); realSet(go, 50); });
  const tick = (ms) => new Promise((r) => realSet(r, ms));
  const look = () => {
    const m = document.body;
    let canvas = '';
    document.querySelectorAll('canvas').forEach((c) => { canvas += c.width + 'x' + c.height + ';'; });
    return (m ? m.innerHTML.length + ':' + m.scrollHeight + ':' + m.scrollWidth : '') + '|' + canvas + '|' + document.querySelectorAll('*').length;
  };
  const busy = () => { try { return !!(window.QA && QA.jobActive && QA.S && QA.S.server && QA.jobActive(QA.S.server.job)); } catch (e) { return false; } };
  window.__settle = async function (limit, fixed) {
    if (fixed !== undefined && busy()) { await tick(fixed); return false; }
    const end = Date.now() + (limit || 5000), horizon = fixed === undefined ? Infinity : Date.now() + fixed;
    const due = () => { for (const t of timers.values()) if (t <= horizon) return true; return false; };
    let last = null, same = 0;
    for (;;) {
      if (window.QA && QA.renderNow) QA.renderNow();
      await frame();
      if (Date.now() > end) return false;
      if (inflight > 0 || due()) { same = 0; last = null; await tick(5); continue; }
      const now = look();
      same = now === last ? same + 1 : 0;
      last = now;
      if (same >= 2) return true;
    }
  };
  window.__settleState = () => ({ inflight, timers: timers.size });
  window.__hold = (pattern) => { held = pattern; };
  window.__release = () => { held = null; releases.splice(0).forEach((r) => r()); };
})();
