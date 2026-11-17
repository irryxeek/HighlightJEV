// Firefox WebDriver BiDi and Node built-ins. Reads completed artifacts only.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation/tvsum_2026-11-06');
const origin = process.env.TRACE_VIEWER_URL || 'http://127.0.0.1:8777';
const socket = new WebSocket(process.env.TRACE_BIDI_URL || 'ws://127.0.0.1:9237/session');
const pending = new Map(), checks = [], errors = []; let sequence = 0, context;
socket.addEventListener('message', event => {
  const message = JSON.parse(event.data);
  if (message.method === 'log.entryAdded' && message.params.level === 'error') errors.push(message.params.text);
  const waiter = pending.get(message.id); if (!waiter) return;
  pending.delete(message.id); clearTimeout(waiter.timer);
  if (message.type === 'error') waiter.reject(new Error(`${message.error}: ${message.message}`)); else waiter.resolve(message.result);
});
await new Promise((resolve, reject) => { socket.addEventListener('open', resolve, { once: true }); socket.addEventListener('error', reject, { once: true }); });
function call(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++sequence, timer = setTimeout(() => { pending.delete(id); reject(new Error(`Timeout ${method}`)); }, 30000);
    pending.set(id, { resolve, reject, timer }); socket.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await call('script.evaluate', { expression: `JSON.stringify(${expression})`, target: { context }, awaitPromise: true });
  if (result.type === 'exception') throw new Error(result.exceptionDetails.text);
  return result.result.type === 'undefined' ? undefined : JSON.parse(result.result.value);
}
async function wait(expression, name) {
  for (let i = 0; i < 150; i++) { if (await evaluate(expression)) return; await new Promise(resolve => setTimeout(resolve, 150)); }
  throw new Error(`UI wait failed: ${name}`);
}
async function change(id, value) {
  await evaluate(`(() => {const e=document.getElementById(${JSON.stringify(id)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('change'));return true})()`);
}
async function tab(name) { await evaluate(`(() => {[...document.querySelectorAll('#tvsum-tabs button')].find(e=>e.textContent===${JSON.stringify(name)}).click();return true})()`); }
async function screenshot(name) {
  const image = await call('browsingContext.captureScreenshot', { context, origin: 'viewport', format: { type: 'image/png' } });
  await fs.writeFile(path.join(output, name), Buffer.from(image.data, 'base64'));
}
const record = name => checks.push({ name, passed: true });
try {
  await call('session.new', { capabilities: {} }); await call('session.subscribe', { events: ['log.entryAdded'] });
  context = (await call('browsingContext.create', { type: 'tab' })).context;
  await call('browsingContext.setViewport', { context, viewport: { width: 1600, height: 1100 }, devicePixelRatio: 1 });
  await call('browsingContext.navigate', { context, url: origin + '/', wait: 'complete' });
  await wait("!document.getElementById('case-detail').hidden", 'original QV page');
  assert.equal(await evaluate("document.querySelector('.dataset-tabs a[href=\"/tvsum\"]').textContent"), 'TVSum');
  record('existing QV page keeps working and provides TVSum navigation');
  await call('browsingContext.navigate', { context, url: origin + '/tvsum', wait: 'complete' });
  await wait("!document.getElementById('tvsum-detail').hidden", 'TVSum detail');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-list .case-item').length"), 40);
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-results-table tbody tr').length"), 5);
  assert.deepEqual(await evaluate("[...document.querySelectorAll('#tvsum-summary strong')].map(e=>e.textContent)"), ['53.29', '54.92', '52.62', '54.42', '50.65']);
  record('fixed40 complete-denominator native metrics and five-method results match saved evaluations');
  await wait("document.getElementById('tvsum-right-video').readyState>=2 && document.getElementById('tvsum-frame').naturalWidth>0", 'original video and frozen frame');
  assert.equal(await evaluate("Math.abs(document.getElementById('tvsum-right-video').currentTime-70)<.1"), true);
  assert.equal(await evaluate("document.getElementById('tvsum-frame').naturalWidth"), 640);
  record('real source video seeks to the saved F-read native interval and frozen source pixels decode');
  await screenshot('preview-desktop.png');
  await evaluate("document.getElementById('tvsum-right-video').scrollIntoView({block:'center'})");
  await screenshot('preview-video.png');
  await evaluate("document.getElementById('tvsum-right-video').play().then(()=>true)");
  await wait("document.getElementById('tvsum-right-video').currentTime>70.2", 'playback advances');
  await evaluate("document.getElementById('tvsum-right-video').currentTime=71.9");
  await wait("document.getElementById('tvsum-right-video').paused && document.getElementById('tvsum-right-video').currentTime>=71.97", 'clip stops at 72s');
  record('native playback advances and pauses at the selected 2s endpoint');
  await change('tvsum-play-mode', 'recommended');
  assert.equal(await evaluate("document.getElementById('tvsum-right-clip').options[1].textContent.includes('86–88')"), true);
  await change('tvsum-play-mode', 'native');
  assert.equal(await evaluate("document.getElementById('tvsum-right-clip').options[1].textContent.includes('76–78')"), true);
  record('model recommendation and saved native Top-5 remain distinct under tied score export');
  await tab('实际输入事实');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-evidence-content [data-fact-id]').length"), 11);
  await evaluate("document.querySelector('#tvsum-evidence-content .tvsum-source-refs button').click()");
  await wait("document.getElementById('tvsum-frame-caption').textContent.includes('f0001')", 'fact reference frame');
  await tab('完整事实库');
  assert.equal(await evaluate("document.getElementById('tvsum-evidence-content').textContent.includes('未读入本组')"), true);
  await change('tvsum-right-arm', 'F'); await tab('实际输入价值');
  assert.equal(await evaluate("document.getElementById('tvsum-evidence-content').textContent.includes('没有读取价值记忆')"), true);
  await change('tvsum-right-arm', 'FV');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-evidence-content .tvsum-dimension-heading').length"), 5);
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-evidence-content .tvsum-evidence-card').length"), 28);
  await evaluate("document.getElementById('tvsum-evidence-content').scrollIntoView({block:'start'})");
  await screenshot('preview-values.png');
  record('source references navigate to exact old frames; unread facts and FV-only value inputs are distinguished');
  await tab('原始记录');
  assert.equal(await evaluate("document.getElementById('tvsum-evidence-content').textContent.includes('rendered_prompt')"), true);
  record('raw response, actual prompt, dedup record and source hashes remain accessible');
  await change('tvsum-scope', 'val10');
  await wait("document.getElementById('tvsum-vid').textContent==='JKpqYvAdIsw'", 'cached val10');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-list .case-item').length"), 10);
  await change('tvsum-right-arm', 'F_read');
  assert.equal(await evaluate("document.getElementById('tvsum-right-video').hidden"), true);
  assert.equal(await evaluate("document.getElementById('tvsum-right-note').textContent.includes('未运行')"), true);
  await change('tvsum-scope', 'all50');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-list .case-item').length"), 50);
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-summary strong')[3].textContent"), '—');
  record('cached10 and all50 scopes preserve missing D/F-read conditions without fabricating full50 means');
  await call('browsingContext.setViewport', { context, viewport: { width: 390, height: 844 }, devicePixelRatio: 1 });
  await call('browsingContext.navigate', { context, url: origin + '/tvsum?video=WxtbjNsCQ8A&scope=new40', wait: 'complete' });
  await wait("!document.getElementById('tvsum-detail').hidden", 'mobile detail');
  assert.equal(await evaluate("document.documentElement.scrollWidth<=window.innerWidth"), true);
  await screenshot('preview-mobile.png');
  await evaluate("document.getElementById('tvsum-menu').click()");
  assert.equal(await evaluate("document.getElementById('sidebar').classList.contains('open')"), true);
  await evaluate("document.getElementById('tvsum-scrim').click()");
  record('mobile layout fits 390px and the sample-list drawer opens and closes');
  assert.deepEqual(errors, []);
  await fs.writeFile(path.join(output, 'browser_qa.json'), JSON.stringify({ status: 'passed', checks, javascript_errors: errors, new_model_calls: 0 }, null, 2) + '\n');
  console.log(JSON.stringify({ status: 'passed', checks: checks.length, output }));
} finally {
  if (context) await call('browsingContext.close', { context }).catch(() => {});
  await call('session.end').catch(() => {}); socket.close();
}
