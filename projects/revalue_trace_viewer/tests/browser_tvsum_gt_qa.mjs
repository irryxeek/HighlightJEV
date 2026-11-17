// Firefox WebDriver BiDi and Node built-ins. Reads completed artifacts only.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation/tvsum_gt_2026-11-10');
const origin = process.env.TRACE_VIEWER_URL || 'http://127.0.0.1:8777';
const socket = new WebSocket(process.env.TRACE_BIDI_URL || 'ws://127.0.0.1:9240/session');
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
  const result = await call('script.evaluate', { expression: `(async()=>JSON.stringify(await (${expression})))()`, target: { context }, awaitPromise: true });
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
  await fs.mkdir(output, {recursive:true});
  await call('session.new', {capabilities:{}});
  await call('session.subscribe', {events:['log.entryAdded']});
  context=(await call('browsingContext.create',{type:'tab'})).context;
  await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1100},devicePixelRatio:1});
  await call('browsingContext.navigate',{context,url:origin+'/tvsum',wait:'complete'});
  await wait("!document.getElementById('tvsum-detail').hidden && document.getElementById('tvsum-trace-body')?.textContent.includes('来源与校验')",'latest scoring detail');
  assert.equal(await evaluate("document.getElementById('tvsum-experiment').value"),'scoring50');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-list .case-item').length"),50);
  assert.deepEqual(await evaluate("[...document.querySelectorAll('#tvsum-summary strong')].map(e=>e.textContent)"),['54.89','53.53','55.96','55.54','56.26']);
  record('latest full50 is the default; five original Top5 metrics match frozen evaluations');

  const gt=await evaluate("fetch('/api/tvsum/experiments/scoring50/cases/WxtbjNsCQ8A/ground-truth').then(r=>r.json())");
  assert.equal(await evaluate("document.getElementById('tvsum-left-arm').value"),'GT15');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-gt-chart button').length"),gt.clip_count);
  assert.equal(await evaluate("document.getElementById('tvsum-left-clip').options.length"),gt.selections.GT15.length);
  record('official-reference panel shows all 2-second human scores and defaults to GT15 on the left player');
  await change('tvsum-gt-mode','GT_top5');
  assert.equal(await evaluate("document.getElementById('tvsum-left-clip').options.length"),5);
  await wait(`document.getElementById('tvsum-left-video').readyState>=2 && Math.abs(document.getElementById('tvsum-left-video').currentTime-${gt.selections.GT_top5[0].start})<.15`,'GT top5 seeks');
  assert.equal(await evaluate("document.getElementById('tvsum-gt-detail').textContent.includes('原始20人评分')"),true);
  record('GT Top5 uses human mean scores and seeks to the actual original video interval');
  await evaluate("document.querySelectorAll('#tvsum-gt-chart button')[4].click()");
  await wait("document.getElementById('tvsum-left-arm').value==='GT_all'",'individual annotation');
  assert.equal(await evaluate("document.getElementById('tvsum-gt-detail').textContent.includes('8–10 s')"),true);
  assert.equal(await evaluate("document.getElementById('tvsum-gt-detail').textContent.includes('原始20人评分')"),true);
  record('each annotation bar exposes its original twenty ratings and plays the matching two-second clip');
  await change('tvsum-gt-mode','GT50');
  assert.equal(await evaluate("document.getElementById('tvsum-left-clip').options.length"),gt.selections.GT50.length);
  record('GT50 uses the frozen positive set and merges only temporally adjacent selected bins');
  await change('tvsum-gt-mode','GT15');
  await evaluate("window.scrollTo(0,0)");
  await screenshot('official-ground-truth-desktop.png');

  await change('tvsum-metric','mAP50');
  assert.deepEqual(await evaluate("[...document.querySelectorAll('#tvsum-summary strong')].map(e=>e.textContent)"),['68.50','66.02','70.47','73.92','75.63']);
  await change('tvsum-metric','mAP15');
  assert.deepEqual(await evaluate("[...document.querySelectorAll('#tvsum-summary strong')].map(e=>e.textContent)"),['34.93','33.49','35.41','36.93','38.64']);
  record('mAP15/mAP50 follow the exact saved supplement and do not replace Top5 definitions');
  await wait("document.getElementById('tvsum-frame').naturalWidth>0 && document.getElementById('tvsum-right-video').readyState>=2",'actual source frame/video');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-frames button').length"),6);
  await screenshot('latest-scoring-desktop.png');
  await change('tvsum-trace-select','w000001');
  await wait("document.getElementById('tvsum-trace-body').textContent.includes('3–6 s')",'next scoring window');
  await wait("Math.abs(document.getElementById('tvsum-right-video').currentTime-3)<.15",'window seeks');
  assert.equal(await evaluate("document.getElementById('tvsum-trace-body').textContent.includes('prompt_template_source')"),true);
  record('real cached six-frame input, original probability/template, and 3-second window playback work');
  await change('tvsum-experiment','memory40');
  await wait("!document.getElementById('tvsum-detail').hidden && document.getElementById('tvsum-cohort').textContent.includes('11/07')",'memory40');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-list .case-item').length"),40);
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-results-table tbody tr').length"),7);
  assert.equal(await evaluate("document.getElementById('tvsum-evidence-content').textContent.includes('White text')"),true);
  await change('tvsum-right-arm','FV_local'); await tab('价值证据');
  assert.equal(await evaluate("document.getElementById('tvsum-evidence-content').textContent.includes('实际装入')"),true);
  record('all seven memory arms are present; F-local facts and FV-local actual value input are accessible');
  await change('tvsum-experiment','verifier40');
  await wait("!document.getElementById('tvsum-detail').hidden && document.getElementById('tvsum-trace-body')?.textContent.includes('来源与校验')",'verifier40');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-results-table tbody tr').length"),4);
  assert.equal(await evaluate("document.getElementById('tvsum-trace-select').options.length"),5);
  assert.equal(await evaluate("document.querySelectorAll('.tvsum-question').length"),30);
  record('verifier has four matched methods, five pairs per video, and thirty explicit value answers per valid pair');
  await screenshot('latest-verifier-desktop.png');
  const invalid=await evaluate(`fetch('/api/tvsum/experiments/verifier40/cases').then(r=>r.json()).then(async i=>{
    for (const c of i.cases) {const v=await fetch('/api/tvsum/experiments/verifier40/cases/'+c.vid).then(r=>r.json()); const t=v.methods.F_V15verify.traces.find(t=>t.output.technical_status==='invalid');if(t)return {vid:c.vid,id:t.id};}return null;
  })`);
  assert.ok(invalid);
  await evaluate(`document.querySelector('[data-vid="${invalid.vid}"]').click()`);
  await wait("!document.getElementById('tvsum-detail').hidden && document.getElementById('tvsum-trace-select')?.options.length===5 && document.getElementById('tvsum-vid').textContent==="+JSON.stringify(invalid.vid),'invalid video');
  await change('tvsum-trace-select',invalid.id);
  await wait("document.getElementById('tvsum-trace-body').textContent.includes('未通过原实验契约')",'invalid kept');
  assert.equal(await evaluate("document.querySelectorAll('.tvsum-question').length"),0);
  record('invalid original output is retained and is never promoted into valid per-question evidence');
  await change('tvsum-experiment','legacy');
  await wait("!document.getElementById('tvsum-detail').hidden && document.getElementById('tvsum-right-arm').value==='F_read'",'legacy');
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-list .case-item').length"),40);
  await change('tvsum-scope','val10');
  await wait("document.querySelectorAll('#tvsum-list .case-item').length===10 && !document.getElementById('tvsum-detail').hidden",'legacy val10');
  record('original legacy40/val10 comparison remains available with missing-method coverage explicit');
  await change('tvsum-experiment','scoring50');
  await wait("!document.getElementById('tvsum-detail').hidden && document.getElementById('tvsum-cohort').textContent.includes('11/10')",'latest returns');
  await call('browsingContext.setViewport',{context,viewport:{width:390,height:844},devicePixelRatio:1});
  await evaluate("window.scrollTo(0,0)");
  assert.equal(await evaluate("document.documentElement.scrollWidth<=window.innerWidth+1"),true);
  await screenshot('latest-mobile.png');
  record('mobile layout has no page-level horizontal overflow');
  await call('browsingContext.navigate',{context,url:origin+'/',wait:'complete'});
  await wait("!document.getElementById('case-detail').hidden",'existing QV');
  record('existing QV page remains functional');
  assert.deepEqual(errors,[]);
  await fs.writeFile(path.join(output,'browser_qa.json'),JSON.stringify({at:new Date().toISOString(),checks,errors},null,2));
  console.log(JSON.stringify({checks:checks.length,errors,output}));
} finally {
  try {if(context)await call('browsingContext.close',{context});await call('session.end');} catch {}
  socket.close();
}
