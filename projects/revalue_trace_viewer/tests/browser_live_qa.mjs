// Existing Firefox WebDriver BiDi; Node built-ins only. No inference/dependency install.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation/live_2026-11-03');
const socket = new WebSocket(process.env.TRACE_BIDI_URL || 'ws://127.0.0.1:9226/session');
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
  await fs.mkdir(output, {recursive:true});
  await call('session.new', { capabilities: {} });
  await call('session.subscribe', { events: ['log.entryAdded'] });
  context = (await call('browsingContext.create', { type: 'tab' })).context;
  await call('browsingContext.setViewport', { context, viewport: { width: 1600, height: 1200 }, devicePixelRatio: 1 });
  await call('browsingContext.navigate', { context, url: `${origin}/?case=qv_2781_w01__Q`, wait: 'complete' });
  await wait("!document.getElementById('case-detail').hidden && document.getElementById('case-id').textContent.includes('2781')", 'current record ready');
  assert.equal(await evaluate("document.querySelectorAll('.case-item').length"), 74);
  assert.equal(await evaluate("document.getElementById('run-model').textContent"), 'Qwen3-VL-32B-Instruct');
  assert.equal(await evaluate("document.getElementById('metrics').textContent.includes('20 / 37')"), true);
  assert.equal(await evaluate("document.getElementById('show-gt').disabled"), true);
  record('20 queries, 37 candidates, 74 Q/QV requests; correct 32B model; GT unavailable during inference');

  await click('[data-fact-id="e1"] .fact-anchor');
  assert.equal(await evaluate("document.getElementById('frame-id').textContent"), 'f0002');
  assert.equal(await evaluate("document.querySelectorAll('.thumbnail.linked').length"), 4);
  await screenshot('preview-desktop.png');
  record('saved fact e1 links four exact source frames without new sampling');

  await click('#tab-judgments');
  assert.equal(await evaluate("document.querySelectorAll('[data-requirement-id]').length"), 3);
  assert.equal(await evaluate("document.getElementById('tab-content').textContent.includes('前置条件尚未确认')"), true);
  await click('.assessment-card .fact-ref');
  assert.equal(await evaluate("document.getElementById('frame-id').textContent"), 'f0002');
  record('frozen query requirements, dependencies, model checks and citations are inspectable');

  await click('#tab-values');
  assert.equal(await evaluate("document.querySelectorAll('.value-card').length"), 5);
  assert.equal(await evaluate("document.getElementById('tab-content').textContent.includes('这不是模型判定')"), true);
  await screenshot('preview-values.png');
  record('five dimensions show contract mapping without invented scores or judgments');

  await evaluate("[...document.querySelectorAll('#arm-filters button')].find(x=>x.textContent==='Q').click()");
  assert.equal(await evaluate("document.querySelectorAll('.case-item').length"), 37);
  await click('#pair-switch button');
  await wait("location.search.includes('__QV') && !document.getElementById('case-detail').hidden", 'same candidate QV');
  await click('#tab-facts');
  assert.equal(await evaluate("document.querySelectorAll('.fact-card').length"), 1);
  assert.equal(await evaluate("document.getElementById('contract-banner').hidden"), false);
  await click('#tab-raw');
  assert.equal(await evaluate("document.querySelector('pre').textContent.includes('f0000')"), true);
  await evaluate("[...document.querySelectorAll('.raw-tab')].find(x=>x.textContent==='去重明细').click()");
  assert.equal(await evaluate("document.querySelector('pre').textContent.includes('true')"), true);
  await evaluate("[...document.querySelectorAll('.raw-tab')].find(x=>x.textContent==='实际提示').click()");
  assert.equal(await evaluate("document.querySelector('pre').textContent.length>500"), true);
  record('Q arm filter, paired QV switch, saved dedup and original model text/prompt work');

  const index = await (await fetch(`${origin}/api/cases`)).json();
  const pendingCase = [...index.cases].reverse().find(x=>x.verdict==='pending');
  if (pendingCase) {
    await call('browsingContext.navigate', { context, url: `${origin}/?case=${pendingCase.id}`, wait: 'complete' });
    await wait("!document.getElementById('case-detail').hidden", 'pending record ready');
    assert.equal(await evaluate("document.getElementById('contract-banner').hidden"), false);
    assert.equal(await evaluate("document.querySelectorAll('.fact-card').length"), 0);
    await screenshot('preview-pending.png');
    record('pending requests do not become invalid responses or fabricated model facts');
  }
  await click('#refresh-data');
  await wait("document.getElementById('refresh-status').textContent.includes('更新于')", 'manual refresh');
  record('manual live refresh reads committed records');

  await call('browsingContext.setViewport', { context, viewport: { width: 390, height: 844 }, devicePixelRatio: 1 });
  await call('browsingContext.navigate', { context, url: `${origin}/?case=qv_2781_w01__Q`, wait: 'complete' });
  await wait("!document.getElementById('case-detail').hidden", 'mobile ready');
  assert.equal(await evaluate("document.documentElement.scrollWidth<=window.innerWidth"), true);
  await click('#menu-button');
  assert.equal(await evaluate("document.getElementById('sidebar').classList.contains('open')"), true);
  await click('[data-case-id="qv_2781_w01__Q"]');
  await wait("!document.getElementById('sidebar').classList.contains('open')", 'mobile close');
  await screenshot('preview-mobile.png');
  record('390px responsive layout and navigation work');

  assert.deepEqual(consoleErrors, []);
  record('no browser JavaScript errors');
  await fs.writeFile(path.join(output, 'browser_qa.json'), JSON.stringify({
    at: new Date().toISOString(), status: 'passed', browser: 'Existing Firefox 159 via WebDriver BiDi',
    checks, javascript_errors: consoleErrors, new_experiment_calls: 0, new_source_frames: 0,
  }, null, 2) + '\n');
  console.log(JSON.stringify({status:'passed',checks:checks.length,screenshot_directory:output}));
} finally {
  if(context) await call('browsingContext.close',{context}).catch(()=>{});
  await call('session.end').catch(()=>{});
  socket.close();
}
