// Existing Firefox WebDriver BiDi; Node built-ins only. No inference/dependency install.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation/video_2026-11-03');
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
  await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1100},devicePixelRatio:1});
  await call('browsingContext.navigate',{context,url:`${origin}/?view=video&case=qv_2781_w02__Q&v=video1`,wait:'complete'});
  await wait("!document.getElementById('video-comparison').hidden && document.getElementById('gt-video').readyState>=2 && document.getElementById('direct-video').readyState>=2",'two real videos decoded');
  await wait("Math.abs(document.getElementById('gt-video').currentTime-56)<.1 && Math.abs(document.getElementById('direct-video').currentTime-37)<.1",'correct clip-relative seek');
  assert.equal(await evaluate("document.getElementById('gt-clip-select').options.length"),2);
  assert.equal(await evaluate("document.getElementById('direct-clip-select').options.length"),9);
  assert.equal(await evaluate("document.getElementById('direct-video').videoWidth"),534);
  assert.equal(await evaluate("document.getElementById('direct-video').paused"),true);
  record('GT 56–60 and Direct 37–41 decode the original 534px video; no extra 60s offset or autoplay');
  await screenshot('preview-video-comparison.png');
  await click('#direct-clip-play');
  await wait("document.getElementById('direct-video').currentTime>37.3",'Direct playback advances');
  await evaluate("document.getElementById('direct-video').currentTime=40.85");
  await wait("document.getElementById('direct-video').paused && document.getElementById('direct-video').currentTime>=40.97",'Direct stops at 41 seconds');
  assert.equal(await evaluate("document.getElementById('direct-video').currentTime<41.1"),true);
  record('actual Direct playback advances and stops at selected end boundary');

  await evaluate("(() => {const s=document.getElementById('gt-clip-select');s.value='1';s.dispatchEvent(new Event('change'));return true})()");
  await wait("Math.abs(document.getElementById('gt-video').currentTime-72)<.1",'second GT seek');
  await click('#gt-clip-play');
  await wait("document.getElementById('gt-video').currentTime>72.3",'GT playback advances');
  assert.equal(await evaluate("document.getElementById('direct-video').paused"),true);
  await evaluate("document.getElementById('gt-video').currentTime=97.85");
  await wait("document.getElementById('gt-video').paused && document.getElementById('gt-video').currentTime>=97.97",'GT stops at 98 seconds');
  record('second GT 72–98 plays the labeled interval and pauses at 98 seconds');

  await evaluate("(() => {const s=document.getElementById('direct-clip-select');s.value='2';s.dispatchEvent(new Event('change'));return true})()");
  await wait("location.search.includes('qv_2781_w03__Q') && Math.abs(document.getElementById('direct-video').currentTime-56)<.1",'Direct candidate switch');
  assert.equal(await evaluate("document.getElementById('gt-clip-select').value"),'1');
  record('switching Direct clip updates the corresponding verifier case and preserves GT selection');

  await call('browsingContext.setViewport',{context,viewport:{width:390,height:844},devicePixelRatio:1});
  await call('browsingContext.navigate',{context,url:`${origin}/?view=video&case=qv_2781_w02__Q&v=video-mobile`,wait:'complete'});
  await wait("!document.getElementById('video-comparison').hidden && document.getElementById('gt-video').readyState>=2",'mobile video ready');
  assert.equal(await evaluate("document.documentElement.scrollWidth<=window.innerWidth"),true);
  await screenshot('preview-video-mobile.png');
  record('mobile players stack without page overflow');

  await call('browsingContext.navigate',{context,url:'http://127.0.0.1:8765/?view=video&case=qv_2781_w02__Q&v=video32',wait:'complete'});
  await wait("!document.getElementById('video-comparison').hidden && document.getElementById('direct-video').readyState>=2",'32B page video ready');
  assert.equal(await evaluate("document.querySelector('.video-source-note').textContent.includes('Qwen3-VL-8B-Instruct')"),true);
  record('32B verifier page correctly labels the same original 8B Direct base');
  assert.deepEqual(consoleErrors,[]);
  await fs.writeFile(path.join(output,'browser_qa.json'),JSON.stringify({at:new Date().toISOString(),status:'passed',checks,javascript_errors:consoleErrors,new_model_calls:0,new_video_encodes:0},null,2)+'\n');
  console.log(JSON.stringify({status:'passed',checks:checks.length,output}));
} finally {
  if(context) await call('browsingContext.close',{context}).catch(()=>{});
  await call('session.end').catch(()=>{});socket.close();
}
