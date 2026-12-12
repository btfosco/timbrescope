// The window's page in a rendering browser, for tests/browser.py: Chrome's DevTools protocol over its WebSocket (Node's
// own). usage: node browser_drive.mjs <plan.json>; plan {devtools, url, width, height, ready, steps: [{eval} | {key,
// times, vk?, code?, mod?, text?} | {wait} | {mouse: selector} | {size: [w, h]}]}; prints [result of each eval] as JSON.
import fs from 'node:fs';

const plan = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const tab = await (await fetch(plan.devtools + '/json/new?about:blank', { method: 'PUT' })).json();
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r, { once: true }));
let n = 0;
const waiting = new Map();
ws.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && waiting.has(m.id)) { const w = waiting.get(m.id); waiting.delete(m.id); if (m.error) w.rej(new Error(JSON.stringify(m.error))); else w.res(m.result); }
  // a dialog the page opens (an alert, a question) would hold every evaluation: said and dismissed
  if (m.method === 'Page.javascriptDialogOpening') { dialogs.push(m.params.message); ws.send(JSON.stringify({ id: ++n, method: 'Page.handleJavaScriptDialog', params: { accept: false } })); }
});
const dialogs = [];
const send = (method, params = {}) => new Promise((res, rej) => { const id = ++n; waiting.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
const ev = async (expr) => {
  const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error('in the page: ' + JSON.stringify(r.exceptionDetails).slice(0, 800));
  return r.result.value;
};
const out = [];
let line = '';
try {
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: plan.width, height: plan.height, deviceScaleFactor: 1, mobile: false });
  await send('Page.navigate', { url: plan.url });
  let ok = false;
  for (let i = 0; i < 300 && !ok; i++) { await sleep(100); try { ok = !!(await ev(plan.ready)); } catch (e) { /* still loading */ } }
  if (!ok) throw new Error('the page never became ready: ' + plan.ready);
  await sleep(300);
  for (const s of plan.steps) {
    if (s.eval !== undefined) out.push(await ev(s.eval));
    else if (s.key) {
      for (let i = 0; i < (s.times || 1); i++) {
        // (mod: the keys held with it, as the protocol counts them: 1 Option, 2 Control, 4 Command, 8 Shift; code: the key's place)
        await send('Input.dispatchKeyEvent', Object.assign({ type: 'keyDown', key: s.key, code: s.code || s.key, windowsVirtualKeyCode: s.vk || 0, modifiers: s.mod || 0 }, s.text ? { text: s.text } : {}));      // text: a key that types or activates (Enter)
        await send('Input.dispatchKeyEvent', { type: 'keyUp', key: s.key, code: s.code || s.key, windowsVirtualKeyCode: s.vk || 0, modifiers: s.mod || 0 });
      }
    } else if (s.wait) await sleep(s.wait);
    else if (s.size) { await send('Emulation.setDeviceMetricsOverride', { width: s.size[0], height: s.size[1], deviceScaleFactor: 1, mobile: false }); await sleep(400); }
    else if (s.mouse) {         // the pointer put over the middle of the first match of a selector
      const r = await ev(`(function () { var e = document.querySelector(${JSON.stringify(s.mouse)}); if (!e) return null; var b = e.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; })()`);
      if (!r) throw new Error('nothing to point at: ' + s.mouse);
      await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: r[0], y: r[1] });
      await sleep(200);
    }
  }
  line = JSON.stringify({ ok: true, out, dialogs });
} catch (e) {
  line = JSON.stringify({ ok: false, error: String(e && e.message || e), out, dialogs });
} finally {
  await fetch(plan.devtools + '/json/close/' + tab.id).catch(() => {});
  ws.close();
  // (the answer written whole before the process ends: on a pipe a write is finished only when its callback runs)
  await new Promise((r) => process.stdout.write(line + '\n', r));
  process.exit(0);
}
