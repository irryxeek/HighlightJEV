// Firefox WebDriver BiDi and Node built-ins. Reads completed artifacts only.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const output = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../validation/tvsum_timeline_2026-11-10');
const origin = process.env.TRACE_VIEWER_URL || 'http://127.0.0.1:8766';
const socket = new WebSocket(process.env.TRACE_BIDI_URL || 'ws://127.0.0.1:9241/session');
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


const record = name => checks.push({name,passed:true});
try {
  await fs.mkdir(output,{recursive:true});
  await call('session.new',{capabilities:{}});await call('session.subscribe',{events:['log.entryAdded']});
  context=(await call('browsingContext.create',{type:'tab'})).context;
  await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1100},devicePixelRatio:1});
  await call('browsingContext.navigate',{context,url:origin+'/tvsum',wait:'complete'});
  await wait("!document.getElementById('tvsum-detail').hidden && document.getElementById('tvsum-trace-body')?.textContent.includes('来源与校验')",'latest loaded');
  const gt=await evaluate("fetch('/api/tvsum/experiments/scoring50/cases/WxtbjNsCQ8A/ground-truth').then(r=>r.json())");
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-timeline [data-reference]').length"),3);
  for (const mode of ['GT_top5','GT15','GT50']) {
    assert.equal(await evaluate(`document.querySelectorAll('#tvsum-timeline [data-reference="${mode}"] button').length`),gt.selections[mode].length);
  }
  assert.equal(await evaluate("document.querySelectorAll('#tvsum-timeline .tvsum-track-row').length"),8);
  record('same timeline shows all three official-reference tracks and all five model tracks');
  await wait("document.getElementById('tvsum-left-video').readyState>=2 && document.getElementById('tvsum-right-video').readyState>=2",'media ready');
  const right=await evaluate("({arm:document.getElementById('tvsum-right-arm').value,time:document.getElementById('tvsum-right-video').currentTime,clip:document.getElementById('tvsum-right-clip').value})");
  const pick=gt.selections.GT15[1]||gt.selections.GT15[0];const pickIndex=gt.selections.GT15.length>1?1:0;
  await evaluate(`document.querySelectorAll('#tvsum-timeline [data-reference="GT15"] button')[${pickIndex}].click()`);
  await wait(`Math.abs(document.getElementById('tvsum-left-video').currentTime-${pick.start})<.15`,'GT15 seeks');
  assert.equal(await evaluate("document.getElementById('tvsum-left-arm').value"),'GT15');
  assert.equal(await evaluate("document.getElementById('tvsum-left-clip').value"),String(pickIndex));
  const after=await evaluate("({arm:document.getElementById('tvsum-right-arm').value,time:document.getElementById('tvsum-right-video').currentTime,clip:document.getElementById('tvsum-right-clip').value})");
  assert.deepEqual(after,right);
  record('clicking official GT15 selects its actual interval on the left and preserves the right model selection');
  await evaluate("document.querySelector('#tvsum-timeline [data-reference=\"GT_top5\"] button').click()");
  await wait(`Math.abs(document.getElementById('tvsum-left-video').currentTime-${gt.selections.GT_top5[0].start})<.15`,'GT top5 seeks');
  assert.equal(await evaluate("document.getElementById('tvsum-left-clip').options.length"),5);
  record('official Top5 track is directly selectable');
  await evaluate("document.querySelector('#tvsum-timeline [data-reference=\"GT50\"] button').focus()");
  await call('input.performActions',{context,actions:[{type:'key',id:'keyboard',actions:[{type:'keyDown',value:String.fromCharCode(0xE007)},{type:'keyUp',value:String.fromCharCode(0xE007)}]}]});
  await wait("document.getElementById('tvsum-left-arm').value==='GT50'",'keyboard GT50');
  record('official reference intervals are keyboard selectable');
  await evaluate("document.querySelector('#tvsum-timeline [data-reference=\"GT15\"] button').click()");
  await evaluate("document.getElementById('tvsum-timeline').scrollIntoView({block:'center'})");
  await screenshot('official-timeline-desktop.png');
  for (const [batch,rows] of [['memory40',10],['verifier40',7],['legacy',8]]) {
    await change('tvsum-experiment',batch);
    await wait(`!document.getElementById('tvsum-detail').hidden && document.querySelectorAll('#tvsum-timeline .tvsum-track-row').length===${rows}`,'timeline '+batch);
    assert.equal(await evaluate("document.querySelectorAll('#tvsum-timeline [data-reference]').length"),3);
  }
  record('official reference tracks remain selectable across memory, verifier and legacy batches');
  await call('browsingContext.setViewport',{context,viewport:{width:390,height:844},devicePixelRatio:1});
  await evaluate("document.getElementById('tvsum-timeline').scrollIntoView({block:'center'})");
  assert.equal(await evaluate("document.documentElement.scrollWidth<=innerWidth+1"),true);
  await screenshot('official-timeline-mobile.png');
  record('timeline stays within the mobile viewport');
  assert.deepEqual(errors,[]);
  await fs.writeFile(path.join(output,'browser_qa.json'),JSON.stringify({at:new Date().toISOString(),checks,errors,origin},null,2));
  console.log(JSON.stringify({checks:checks.length,errors,output}));
} finally {
  try {if(context)await call('browsingContext.close',{context});await call('session.end');} catch {}
  socket.close();
}
