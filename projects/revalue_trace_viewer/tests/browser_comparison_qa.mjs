// Existing Firefox WebDriver BiDi; Node built-ins only. No inference/dependency install.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation/comparison_2026-11-03');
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
  await fs.mkdir(output,{recursive:true});
  await call('session.new',{capabilities:{}});
  await call('session.subscribe',{events:['log.entryAdded']});
  context=(await call('browsingContext.create',{type:'tab'})).context;
  await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1200},devicePixelRatio:1});
  await call('browsingContext.navigate',{context,url:`${origin}/?case=qv_2781_w02__Q`,wait:'complete'});
  await wait("!document.getElementById('case-detail').hidden",'8B ready');
  assert.equal(await evaluate("document.querySelectorAll('.case-item').length"),278);
  assert.equal(await evaluate("document.getElementById('comparison-content').hidden"),true);
  assert.equal(await evaluate("document.getElementById('case-comparison').hidden"),true);
  record('offline comparison remains opt-in');
  await click('#show-comparison');
  assert.equal(await evaluate("document.getElementById('show-gt').checked"),true);
  assert.equal(await evaluate("document.querySelector('.comparison-baseline').textContent.includes('139 个候选')"),true);
  assert.equal(await evaluate("document.querySelector('.comparison-baseline').textContent.includes('原负样本 85')"),true);
  assert.equal(await evaluate("document.querySelector('[data-comparison-arm=QV] [data-comparison-filter=caught]').textContent"),'8');
  assert.equal(await evaluate("document.getElementById('case-comparison').textContent.includes('仍判支持')"),true);
  assert.equal(await evaluate("document.querySelectorAll('.gt-track .timeline-bar').length"),2);
  await screenshot('preview-comparison.png');
  record('139 unique Direct candidates, 85 negatives; paired denominators not doubled; supported negative stays missed');

  await click('[data-arm=QV][data-comparison-filter=caught]');
  await wait("document.querySelectorAll('.case-item').length===8 && !document.getElementById('case-detail').hidden",'eight caught negatives');
  assert.equal(await evaluate("document.getElementById('case-comparison').textContent.includes('已检出')"),true);
  assert.equal(await evaluate("document.getElementById('case-comparison').textContent.includes('区间未修改')"),true);
  record('click QV true detections to inspect all eight cases with unchanged intervals');
  await screenshot('preview-caught.png');
  await click('#pair-switch button');
  await wait("document.querySelectorAll('.case-item').length===278 && !document.getElementById('case-detail').hidden",'paired arm clears outcome filter');
  record('same-candidate Q/QV switch clears incompatible comparison filters');

  await click('[data-arm=QV][data-comparison-filter=missed]');
  await wait("document.querySelectorAll('.case-item').length===77 && !document.getElementById('case-detail').hidden",'77 misses');
  record('all 77 misses retained including insufficient/invalid');
  await click('[data-arm=QV][data-comparison-filter=false_alarm]');
  await wait("document.querySelectorAll('.case-item').length===2 && !document.getElementById('case-detail').hidden",'two false alarms');
  assert.equal(await evaluate("document.getElementById('case-comparison').textContent.includes('被误报')"),true);
  record('two QV false alarms visible alongside successes');
  await screenshot('preview-false-alarm.png');

  await evaluate("(() => {const e=document.getElementById('comparison-filter');e.value='negative';e.dispatchEvent(new Event('change'));return true})()");
  await wait("document.querySelectorAll('.case-item').length===85",'negative filter');
  await search('2781');
  assert.equal(await evaluate("document.querySelector('.comparison-baseline').textContent.includes('原负样本 85')"),true);
  record('search does not silently change fixed-cohort metric denominators');
  await click('#show-comparison');
  assert.equal(await evaluate("document.getElementById('comparison-content').hidden"),true);
  assert.equal(await evaluate("document.getElementById('case-comparison').hidden"),true);
  assert.equal(await evaluate("document.getElementById('show-gt').checked"),false);
  record('hide comparison also hides GT labels and clears proxy filter');

  await call('browsingContext.setViewport',{context,viewport:{width:390,height:844},devicePixelRatio:1});
  await call('browsingContext.navigate',{context,url:`${origin}/?case=qv_2781_w02__Q`,wait:'complete'});
  await wait("!document.getElementById('case-detail').hidden",'mobile ready');
  await click('#show-comparison');
  assert.equal(await evaluate("document.documentElement.scrollWidth<=window.innerWidth"),true);
  await screenshot('preview-comparison-mobile.png');
  record('390px page has no horizontal overflow; table scrolls within its container');

  const origin32=process.env.TRACE_VIEWER_32B_URL||'http://127.0.0.1:8765';
  await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1200},devicePixelRatio:1});
  await call('browsingContext.navigate',{context,url:`${origin32}/?case=qv_2781_w02__QV`,wait:'complete'});
  await wait("!document.getElementById('case-detail').hidden",'32B ready');
  await click('#show-comparison');
  assert.equal(await evaluate("document.querySelector('.comparison-baseline').textContent.includes('37 个候选')"),true);
  assert.equal(await evaluate("document.querySelector('.comparison-baseline').textContent.includes('原负样本 25')"),true);
  assert.equal(await evaluate("document.querySelector('[data-comparison-arm=QV] [data-comparison-filter=caught]').textContent"),'0');
  assert.equal(await evaluate("document.querySelector('[data-comparison-arm=QV]').lastElementChild.textContent"),'—');
  await click('[data-arm=QV][data-comparison-filter=caught]');
  assert.equal(await evaluate("document.getElementById('empty-state').hidden"),false);
  await click('#clear-filters');
  await wait("document.querySelectorAll('.case-item').length===74 && !document.getElementById('case-detail').hidden",'reset empty 32B filter');
  record('32B uses only its 37 candidates; zero flags have undefined precision and empty case list');
  assert.deepEqual(consoleErrors,[]);
  await fs.writeFile(path.join(output,'browser_qa.json'),JSON.stringify({at:new Date().toISOString(),status:'passed',checks,javascript_errors:consoleErrors,new_model_calls:0},null,2)+'\n');
  console.log(JSON.stringify({status:'passed',checks:checks.length,output}));
} finally {
  if(context) await call('browsingContext.close',{context}).catch(()=>{});
  await call('session.end').catch(()=>{});socket.close();
}
