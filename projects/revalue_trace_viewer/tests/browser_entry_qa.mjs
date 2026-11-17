// Existing Firefox WebDriver BiDi; Node built-ins only. No inference/dependency install.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation/comparison_entry_2026-11-03');
const socket = new WebSocket(process.env.TRACE_BIDI_URL || 'ws://127.0.0.1:9226/session');
const origin = process.env.TRACE_VIEWER_URL || 'http://127.0.0.1:8766';
const pending = new Map(); let sequence = 0; const consoleErrors = [], checks = [];
socket.addEventListener('message', event => {
  const message = JSON.parse(event.data);
  if (message.method === 'log.entryAdded' && message.params.level === 'error') consoleErrors.push(message.params);
  const waiter = pending.get(message.id);
  if (!waiter) return;
  pending.delete(message.id); clearTimeout(waiter.timer);
  if (message.type === 'error') waiter.reject(new Error(`${message.error}: ${message.message}`));
  else waiter.resolve(message.result);
});
await new Promise((resolve, reject) => { socket.addEventListener('open', resolve, { once: true }); socket.addEventListener('error', reject, { once: true }); });
function call(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`Timeout: ${method}`)); }, 20000);
    pending.set(id, { resolve, reject, timer }); socket.send(JSON.stringify({ id, method, params }));
  });
}
let context;
async function evaluate(expression) {
  const result = await call('script.evaluate', { expression: `JSON.stringify(${expression})`, target: { context }, awaitPromise: true });
  if (result.type === 'exception') throw new Error(result.exceptionDetails.text);
  return result.result.type === 'undefined' ? undefined : JSON.parse(result.result.value);
}
async function wait(expression, label) {
  for (let i = 0; i < 80; i++) {
    if (await evaluate(expression)) return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error(`UI wait failed: ${label}`);
}
async function click(selector) {
  await evaluate(`(() => {const el=document.querySelector(${JSON.stringify(selector)});if(!el)throw new Error('Missing '+${JSON.stringify(selector)});el.click();return true})()`);
}
async function search(text) {
  await evaluate(`(() => {const el=document.getElementById('search');el.value=${JSON.stringify(text)};el.dispatchEvent(new Event('input',{bubbles:true}));return true})()`);
}
async function screenshot(filename) {
  await wait("document.getElementById('main-frame').complete && document.getElementById('main-frame').naturalWidth > 0", 'main image');
  const image = await call('browsingContext.captureScreenshot', { context, origin: 'viewport', format: { type: 'image/png' } });
  await fs.writeFile(path.join(output, filename), Buffer.from(image.data, 'base64'));
}
function record(name) { checks.push({ name, passed: true }); }

try {
  await call('session.new',{capabilities:{}});
  await call('session.subscribe',{events:['log.entryAdded']});
  context=(await call('browsingContext.create',{type:'tab'})).context;
  await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1000},devicePixelRatio:1});
  for (const port of [8766,8765]) {
    await call('browsingContext.navigate',{context,url:`http://127.0.0.1:${port}/?view=compare&v=20261103-entry`,wait:'complete'});
    await wait("document.getElementById('show-comparison').checked && !document.getElementById('comparison-content').hidden",'direct link expands comparison');
    assert.equal(await evaluate("document.getElementById('direct-comparison').getBoundingClientRect().top>=document.querySelector('.topbar').getBoundingClientRect().bottom"),true);
    assert.equal(await evaluate("document.getElementById('direct-comparison').getBoundingClientRect().top<window.innerHeight/2"),true);
    if(port===8766) await screenshot('direct-entry.png');
    record(`${port}: comparison link opens GT table and scrolls below fixed header`);
  }
  await call('browsingContext.navigate',{context,url:'http://127.0.0.1:8766/?v=20261103-entry-button',wait:'complete'});
  await wait("!document.getElementById('case-detail').hidden",'default page ready');
  assert.equal(await evaluate("document.getElementById('show-comparison').checked"),false);
  await click('#open-comparison');
  assert.equal(await evaluate("document.getElementById('show-comparison').checked"),true);
  record('visible title shortcut opens the offline comparison');
  assert.deepEqual(consoleErrors,[]);
  await fs.writeFile(path.join(output,'browser_qa.json'),JSON.stringify({at:new Date().toISOString(),status:'passed',checks,javascript_errors:consoleErrors},null,2)+'\n');
  console.log(JSON.stringify({status:'passed',checks:checks.length}));
} finally {
  if(context) await call('browsingContext.close',{context}).catch(()=>{});
  await call('session.end').catch(()=>{});socket.close();
}
