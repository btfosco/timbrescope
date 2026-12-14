// The window's page in a rendering browser, for tests/browser.py: Chrome's DevTools protocol over its WebSocket (Node's
// own). Two ways to run it:
//   node browser_drive.mjs <plan.json>   one plan, its answer printed as one line of JSON (as it always was)
//   node browser_drive.mjs --serve       a plan per line read from stdin, an answer per line written to stdout, for as
//                                        long as stdin stays open: one process for all of a test process's plans
// A plan {devtools, url, width, height, ready, steps: [{eval} | {key, times, vk?, code?, mod?, text?} | {wait} |
// {mouse: selector} | {size: [w, h]} | {tab: 1 | -1} | {ax: true} | {tabwalk: {start, stop, max}}], context?} (tab: the
// Tab key, with Shift for -1; ax: Chrome's accessibility tree put in the page as window.__ax; tabwalk: Tab pressed after
// the expression `start` until `stop` reads false: tests/a11y_tree.py) opens a tab of its own (in the browser context
// `context` when given),
// loads the page, waits for `ready`, then for the page to be still (tests/settle.js), runs the steps and closes the tab;
// its answer is {ok, out: [result of each eval], dialogs} or {ok: false, error}. In --serve mode two more requests:
// {op: "context", devtools} makes a browser context (storage of its own, as a fresh profile has) and answers {ok, id};
// {op: "dispose", devtools, id} removes one. A tab is opened in the background, as /json/new opens one: the page does
// not have the focus (document.hasFocus() false), as it never had.
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SETTLE = fs.readFileSync(path.join(HERE, 'settle.js'), 'utf8');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// one WebSocket to a DevTools endpoint: send(method, params) -> result; events to `on`
const connect = async (url, on) => {
  const ws = new WebSocket(url);
  await new Promise((res, rej) => { ws.addEventListener('open', res, { once: true }); ws.addEventListener('error', () => rej(new Error('no DevTools connection at ' + url)), { once: true }); });
  let n = 0;
  const waiting = new Map();
  ws.addEventListener('message', (e) => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) { const w = waiting.get(m.id); waiting.delete(m.id); if (m.error) w.rej(new Error(JSON.stringify(m.error))); else w.res(m.result); }
    else if (m.method && on) on(m, send);
  });
  const send = (method, params = {}) => new Promise((res, rej) => { const id = ++n; waiting.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
  return { send, close: () => ws.close() };
};

const browsers = new Map();          // devtools address -> the browser's own connection (for contexts and tabs in them)
const browserOf = async (devtools) => {
  if (!browsers.has(devtools)) {
    const v = await (await fetch(devtools + '/json/version')).json();
    browsers.set(devtools, await connect(v.webSocketDebuggerUrl));
  }
  return browsers.get(devtools);
};

const runPlan = async (plan) => {
  const out = [], dialogs = [];
  let tab = null, page = null, br = null;
  try {
    if (plan.context) {
      br = await browserOf(plan.devtools);
      const t = await br.send('Target.createTarget', { url: 'about:blank', browserContextId: plan.context, background: true });
      tab = { id: t.targetId, webSocketDebuggerUrl: plan.devtools.replace(/^http/, 'ws') + '/devtools/page/' + t.targetId };
    } else {
      tab = await (await fetch(plan.devtools + '/json/new?about:blank', { method: 'PUT' })).json();
    }
    // a dialog the page opens (an alert, a question) would hold every evaluation: said and dismissed
    page = await connect(tab.webSocketDebuggerUrl, (m, send) => {
      if (m.method === 'Page.javascriptDialogOpening') { dialogs.push(m.params.message); send('Page.handleJavaScriptDialog', { accept: false }).catch(() => {}); }
    });
    const send = page.send;
    const ev = async (expr) => {
      const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error('in the page: ' + JSON.stringify(r.exceptionDetails).slice(0, 800));
      return r.result.value;
    };
    const still = (ms) => ev(`window.__settle ? window.__settle(5000, ${ms}) : new Promise(function (r) { setTimeout(r, ${ms}); })`);
    await send('Runtime.enable');
    await send('Page.enable');
    await send('Page.addScriptToEvaluateOnNewDocument', { source: SETTLE });
    await send('Emulation.setDeviceMetricsOverride', { width: plan.width, height: plan.height, deviceScaleFactor: 1, mobile: false });
    await send('Page.navigate', { url: plan.url });
    let ok = false;
    for (let i = 0; i < 300 && !ok; i++) { await sleep(100); try { ok = !!(await ev(plan.ready)); } catch (e) { /* still loading */ } }
    if (!ok) throw new Error('the page never became ready: ' + plan.ready);
    await still(300);
    for (const s of plan.steps) {
      if (s.eval !== undefined) out.push(await ev(s.eval));
      else if (s.key) {
        for (let i = 0; i < (s.times || 1); i++) {
          // (mod: the keys held with it, as the protocol counts them: 1 Option, 2 Control, 4 Command, 8 Shift; code: the key's place)
          await send('Input.dispatchKeyEvent', Object.assign({ type: 'keyDown', key: s.key, code: s.code || s.key, windowsVirtualKeyCode: s.vk || 0, modifiers: s.mod || 0 }, s.text ? { text: s.text } : {}));      // text: a key that types or activates (Enter)
          await send('Input.dispatchKeyEvent', { type: 'keyUp', key: s.key, code: s.code || s.key, windowsVirtualKeyCode: s.vk || 0, modifiers: s.mod || 0 });
        }
      } else if (s.tab) {          // the Tab key as a person presses it (with Shift where s.tab is -1)
        const k = { key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9, modifiers: s.tab < 0 ? 8 : 0 };
        await send('Input.dispatchKeyEvent', Object.assign({ type: 'rawKeyDown' }, k));
        await send('Input.dispatchKeyEvent', Object.assign({ type: 'keyUp' }, k));
      } else if (s.ax) {           // Chrome's accessibility tree, put in the page as window.__ax (tests/a11y_measure.js reads it)
        // (each node with its role, name, description, value and states, and the mark data-ax of the element it is of)
        await send('DOM.enable');
        await send('Accessibility.enable');
        const doc = await send('DOM.getDocument', { depth: -1 }), mark = new Map();
        const walk = (n) => {
          const at = n.attributes || [];
          for (let i = 0; i < at.length; i += 2) if (at[i] === 'data-ax') mark.set(n.backendNodeId, at[i + 1]);
          (n.children || []).forEach(walk);
        };
        walk(doc.root);
        const tree = await send('Accessibility.getFullAXTree');
        const val = (x) => (x && x.value !== undefined ? x.value : '');
        const nodes = tree.nodes.map((n) => {
          const pr = {};
          (n.properties || []).forEach((p) => { const v = p.value && p.value.value; if (v !== undefined && typeof v !== 'object') pr[p.name] = v; });
          return { i: n.nodeId, p: n.parentId || null, ig: !!n.ignored, r: val(n.role), n: String(val(n.name)), d: String(val(n.description)), v: String(val(n.value)), x: mark.get(n.backendDOMNodeId) || null, pr };
        });
        await send('Runtime.evaluate', { expression: 'window.__ax = ' + JSON.stringify(nodes) + '; true', returnByValue: true });
        await send('Accessibility.disable');
      } else if (s.tabwalk) {      // Tab pressed from the top of the page until the page says the walk is over (s.tabwalk: its JS)
        if (await ev(s.tabwalk.start)) {
          for (let i = 0; i < (s.tabwalk.max || 600); i++) {
            const k = { key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9, modifiers: 0 };
            await send('Input.dispatchKeyEvent', Object.assign({ type: 'rawKeyDown' }, k));
            await send('Input.dispatchKeyEvent', Object.assign({ type: 'keyUp' }, k));
            if (!(await ev(s.tabwalk.stop))) break;
          }
        }
      } else if (s.wait) await sleep(s.wait);
      else if (s.size) { await send('Emulation.setDeviceMetricsOverride', { width: s.size[0], height: s.size[1], deviceScaleFactor: 1, mobile: false }); await still(400); }
      else if (s.mouse) {         // the pointer put over the middle of the first match of a selector
        const r = await ev(`(function () { var e = document.querySelector(${JSON.stringify(s.mouse)}); if (!e) return null; var b = e.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; })()`);
        if (!r) throw new Error('nothing to point at: ' + s.mouse);
        await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: r[0], y: r[1] });
        await sleep(200);
      }
    }
    return { ok: true, out, dialogs };
  } catch (e) {
    return { ok: false, error: String(e && e.message || e), out, dialogs };
  } finally {
    if (tab) {
      if (br) await br.send('Target.closeTarget', { targetId: tab.id }).catch(() => {});
      else await fetch(plan.devtools + '/json/close/' + tab.id).catch(() => {});
    }
    if (page) page.close();
  }
};

const request = async (req) => {
  if (req.op === 'context') return { ok: true, id: (await (await browserOf(req.devtools)).send('Target.createBrowserContext', { disposeOnDetach: false })).browserContextId };
  if (req.op === 'dispose') { await (await browserOf(req.devtools)).send('Target.disposeBrowserContext', { browserContextId: req.id }); return { ok: true }; }
  return runPlan(req);
};

// (an answer written whole before the next is read, or the process ends: on a pipe a write is finished only when its callback runs)
const answer = (obj) => new Promise((r) => process.stdout.write(JSON.stringify(obj) + '\n', r));

if (process.argv[2] === '--serve') {
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of rl) {
    if (!line.trim()) continue;
    let ans;
    try { ans = await request(JSON.parse(line)); } catch (e) { ans = { ok: false, error: String(e && e.message || e) }; }
    await answer(ans);
  }
  for (const b of browsers.values()) b.close();
  process.exit(0);
} else {
  await answer(await runPlan(JSON.parse(fs.readFileSync(process.argv[2], 'utf8'))));
  process.exit(0);
}
