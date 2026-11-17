// Existing Firefox WebDriver BiDi; Node built-ins only. No inference/dependency install.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation');
const socket = new WebSocket(process.env.TRACE_BIDI_URL || 'ws://127.0.0.1:9224/session');
const origin = process.env.TRACE_VIEWER_URL || 'http://127.0.0.1:8765';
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
  await call('session.new', { capabilities: {} });
  await call('session.subscribe', { events: ['log.entryAdded'] });
  context = (await call('browsingContext.create', { type: 'tab' })).context;
  await call('browsingContext.setViewport', { context, viewport: { width: 1600, height: 1200 }, devicePixelRatio: 1 });
  await call('browsingContext.navigate', { context, url: `${origin}/?case=qv_9572_w01`, wait: 'complete' });
  await wait("!document.getElementById('case-detail').hidden && document.getElementById('case-id').textContent.includes('9572')", 'real record ready');
  assert.equal(await evaluate("document.querySelectorAll('.case-item').length"), 139);
  assert.equal(await evaluate("document.getElementById('show-gt').checked"), false);
  assert.equal(await evaluate("document.querySelectorAll('.fact-card').length"), 6);
  record('139 candidates, actual query, six facts, GT hidden by default');
  assert.equal(await evaluate("getComputedStyle(document.getElementById('menu-button')).display"), 'none');
  assert.equal(await evaluate("(() => {const l=document.getElementById('case-list').getBoundingClientRect(),c=document.querySelector('.case-item.active').getBoundingClientRect();return c.top>=l.top&&c.bottom<=l.bottom})()"), true);
  record('desktop menu is hidden and selected deep-linked candidate is visible in sidebar');

  await click('#play-frames');
  await click('[data-fact-id="e2"] .fact-anchor');
  assert.equal(await evaluate("document.getElementById('frame-id').textContent"), 'f0057');
  assert.equal(await evaluate("document.querySelectorAll('.thumbnail.linked').length"), 4);
  assert.equal(await evaluate("document.getElementById('main-frame').naturalWidth"), 512);
  assert.equal(await evaluate("document.getElementById('play-frames').getAttribute('aria-label')"), '播放采样帧');
  record('e2 reference selects f0057 and highlights exactly four saved frames');
  await screenshot('preview-desktop.png');

  await click('#tab-judgments');
  assert.equal(await evaluate("document.querySelectorAll('.assessment-card').length"), 3);
  await click('.assessment-card .fact-ref');
  assert.equal(await evaluate("document.getElementById('frame-id').textContent"), 'f0056');
  record('query/boundary tabs and fact-to-frame navigation work');

  await click('#tab-values');
  assert.equal(await evaluate("document.querySelectorAll('.value-card').length"), 5);
  assert.equal(await evaluate("[...document.querySelectorAll('.value-card .pill')].every(x=>x.textContent==='不适用')"), true);
  await screenshot('preview-values.png');
  record('all five original NA value states remain visible');

  await click('#tab-raw');
  await evaluate("[...document.querySelectorAll('.raw-tab')].find(x=>x.textContent==='实际提示').click()");
  assert.equal(await evaluate("document.querySelector('pre').textContent.includes('Original query (verbatim)')"), true);
  await evaluate("[...document.querySelectorAll('.raw-tab')].find(x=>x.textContent==='Direct 输出').click()");
  assert.equal(await evaluate("document.querySelector('pre').textContent"), '[28.00, 37.00]');
  record('frozen prompt and original Direct response are inspectable');

  await click('#show-gt');
  assert.equal(await evaluate("document.getElementById('evaluation-strip').hidden"), false);
  assert.equal(await evaluate("document.getElementById('evaluation-strip').textContent.includes('0.9000')"), true);
  await click('#timeline-scale');
  assert.equal(await evaluate("[...document.querySelectorAll('.timeline-ticks span')].at(-1).textContent"), '150');
  record('GT comparison is opt-in; full timeline ends at 150 seconds');

  await evaluate("[...document.querySelectorAll('.filter-chip')].find(x=>x.textContent.startsWith('引用无效')).click()");
  await wait("document.querySelectorAll('.case-item').length===58", 'invalid filter');
  await search('qv_448_w01');
  await wait("!document.getElementById('case-detail').hidden && document.getElementById('case-id').textContent.includes('448')", 'invalid case');
  await click('#tab-facts');
  assert.equal(await evaluate("document.getElementById('contract-banner').hidden"), false);
  assert.equal(await evaluate("document.getElementById('tab-content').textContent.includes('facts = []')"), true);
  assert.equal(await evaluate("document.querySelectorAll('.fact-card').length"), 0);
  await screenshot('preview-invalid.png');
  record('58 invalid candidates remain selectable; empty facts do not get fabricated');

  await search('no-such-case-xyznothing');
  assert.equal(await evaluate("document.getElementById('empty-state').hidden"), false);
  assert.equal(await evaluate("document.querySelectorAll('.case-item').length"), 0);
  await click('#clear-filters');
  await wait("!document.getElementById('case-detail').hidden", 'reset');
  assert.equal(await evaluate("document.querySelectorAll('.case-item').length"), 139);
  record('empty search and reset restore the complete original cohort');

  await call('browsingContext.setViewport', { context, viewport: { width: 390, height: 844 }, devicePixelRatio: 1 });
  await call('browsingContext.navigate', { context, url: `${origin}/?case=qv_9572_w01`, wait: 'complete' });
  await wait("!document.getElementById('case-detail').hidden", 'mobile ready');
  assert.equal(await evaluate("document.documentElement.scrollWidth<=window.innerWidth"), true);
  await click('#menu-button');
  assert.equal(await evaluate("document.getElementById('sidebar').classList.contains('open')"), true);
  await click('[data-case-id="qv_9572_w01"]');
  await wait("!document.getElementById('sidebar').classList.contains('open')", 'mobile menu close');
  await click('#zoom-frame');
  assert.equal(await evaluate("document.getElementById('image-dialog').open"), true);
  await click('#close-dialog');
  await screenshot('preview-mobile.png');
  record('390px layout has no overflow; drawer and image dialog work');

  assert.deepEqual(consoleErrors, []);
  record('no browser JavaScript errors');
  await fs.writeFile(path.join(output, 'browser_qa.json'), JSON.stringify({
    at: new Date().toISOString(), status: 'passed', browser: 'Existing Firefox 158 via WebDriver BiDi',
    checks, javascript_errors: consoleErrors, model_calls: 0, new_source_frames: 0,
  }, null, 2) + '\n');
  console.log(JSON.stringify({ status: 'passed', checks: checks.length, screenshot_directory: output }));
} finally {
  // Close only the context created by this QA script; the owned browser is torn down by the caller.
  if (context) await call('browsingContext.close', { context }).catch(() => {});
  await call('session.end').catch(() => {});
  socket.close();
}
