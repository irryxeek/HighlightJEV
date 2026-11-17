// Exercise the real page handlers with an in-memory DOM/API; no server or model.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';
import { formatSeconds as sec, states, valueDimensions } from '../web/model.mjs';

const source = (await fs.readFile(new URL('../web/tvsum.js', import.meta.url), 'utf8'))
  .replace(/^import .*;\n/, '');

class Element {
  constructor(tag, registry) {
    Object.assign(this, { tag, registry, children: [], listeners: {}, dataset: {}, attributes: {},
      style: { setProperty() {} }, classList: { remove() {}, toggle() {} }, hidden: false,
      readyState: 4, currentTime: 0, paused: true, parent: null, root: false, value: '' });
  }
  set id(value) { this.registry.set(value, this); this._id = value; }
  get id() { return this._id; }
  get isConnected() { return this.root || Boolean(this.parent?.isConnected); }
  set textContent(value) { this._text = String(value); this.replaceChildren(); }
  get textContent() { return (this._text || '') + this.children.map(c => c.textContent).join(''); }
  append(...children) { for (const c of children) { c.parent = this; this.children.push(c); } }
  replaceChildren(...children) {
    for (const c of this.children) c.parent = null;
    this.children = []; this.append(...children);
    if (this.tag === 'select') this.value = children[0]?.value || '';
  }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  dispatch(name) { for (const fn of this.listeners[name] || []) fn({ target: this }); }
  click() { this.dispatch('click'); }
  pause() { this.paused = true; }
  play() { this.paused = false; this.dispatch('play'); }
  scrollIntoView() {}
  querySelector(selector) {
    return this.children.find(c => selector === 'tbody' ? c.tag === 'tbody' : c.value === 'recommended');
  }
}

async function setup() {
  const elements = new Map(), calls = [], deferred = new Map();
  const get = id => {
    if (!elements.has(id)) {
      const tag = id.endsWith('-clip') || id.endsWith('-arm') || id.endsWith('-mode') ? 'select' : id.endsWith('-video') ? 'video' : 'div';
      const el = new Element(tag, elements); el.id = id; el.root = true;
    }
    return elements.get(id);
  };
  const document = {
    getElementById: get, createElement: tag => new Element(tag, elements),
    querySelectorAll: selector => selector === 'video' ? [get('tvsum-left-video'), get('tvsum-right-video')] : [],
  };
  get('tvsum-results-table').append(new Element('tbody', elements));
  const recommended = new Element('option', elements); recommended.value = 'recommended';
  get('tvsum-play-mode').append(recommended);
  const clips = [120, 114, 90, 60, 30].map(start => ({ clip_id: start / 2, start, end: start + 2 }));
  const traces = clips.map(c => ({ id: `w${String(c.start / 3).padStart(6, '0')}`, title: String(c.start), interval: [c.start, c.start + 3] }));
  const methods = ['REZE_8B', 'revised_27B'].map(id => ({ id, label: id, description: '', color: '#123' }));
  const record = {
    vid: 'fixture', duration: 150, clip_count: 75, query: 'Highlight', media: { available: true, url: '/fixture.mp4' }, frames: [],
    methods: Object.fromEntries(methods.map(m => [m.id, { id: m.id, available: true, top5: clips, groups: [],
      traces, metric: { Top5_AP: 50 }, source_bindings: [] }])),
  };
  const gtClips = Array.from({ length: 75 }, (_, i) => ({ clip_id: i, start: 2 * i, end: 2 * i + 2, mean_score: 3, std: 1, ratings: [3] }));
  const gt = { available: true, clips: gtClips, selections: { GT15: [gtClips[10], gtClips[20]],
    GT_top5: gtClips.slice(0, 5), GT50: [gtClips[30]], GT_all: gtClips }, source: {} };
  const index = { methods, cases: [{ vid: 'fixture', duration: 150, metrics: { REZE_8B: 50, revised_27B: 50 } }],
    scopes: [{ id: 'full50', video_ids: ['fixture'], metrics: Object.fromEntries(methods.map(m => [m.id, { map: 50, count: 1, denominator: 1 }])) }] };
  const response = data => ({ ok: true, json: async () => data });
  let hold = false;
  const fetch = async url => {
    calls.push(url);
    if (url === '/api/tvsum/experiments') return response({ default: 'scoring50', experiments: [{ id: 'scoring50', right: 'revised_27B', default_scope: 'full50' }] });
    if (url.endsWith('/cases')) return response(index);
    if (url.endsWith('/ground-truth')) return response(gt);
    if (url.endsWith('/fixture')) return response(record);
    const id = url.split('/').at(-1), trace = traces.find(t => t.id === id);
    assert.ok(trace, `Unexpected API route: ${url}`);
    const data = { trace: { ...trace, score: .75 }, frames: [{ id: `frame_${id}`, pts: trace.interval[0], url: `/frames/${id}.png`, source_frame_id: 1 }] };
    if (hold) return new Promise(resolve => deferred.set(id, () => resolve(response(data))));
    return response(data);
  };
  const context = vm.createContext({ sec, states, valueDimensions, document, fetch, URL, Blob, setTimeout,
    window: { addEventListener() {} }, location: { href: 'http://fixture/tvsum' }, history: { replaceState() {} } });
  const page = await vm.runInContext(`(async () => { ${source}\nreturn { state, players }; })()`, context);
  const flush = async () => { for (let i = 0; i < 8; i++) await new Promise(resolve => setImmediate(resolve)); };
  await flush();
  assert.equal(get('tvsum-error').hidden, true, get('tvsum-error').textContent);
  return { get, page, calls, flush, deferred, hold: () => { hold = true; } };
}

function traceCalls(app) { return app.calls.filter(p => p.includes('/traces/')); }
function methodRow(app) { return app.get('tvsum-results-table').querySelector('tbody').children[1]; }

test('table Top-5 clicks bind video, selected call and input frames to the same target', async () => {
  const app = await setup(), row = methodRow(app);
  for (const [i, start] of [120, 114, 90, 60, 30].entries()) {
    const before = traceCalls(app).length;
    row.children[4].children[i].click(); await app.flush();
    const id = `w${String(start / 3).padStart(6, '0')}`;
    assert.equal(app.get('tvsum-right-video').currentTime, start);
    assert.equal(app.get('tvsum-right-clip').value, String(i));
    assert.equal(app.get('tvsum-trace-select').value, id);
    assert.equal(app.get('tvsum-frame').src, `/frames/${id}.png`);
    assert.equal(traceCalls(app).length - before, 1);
    assert.ok(traceCalls(app).at(-1).endsWith(`/revised_27B/${id}`));
  }
});

test('timeline and interval dropdown refresh evidence as well as video', async () => {
  const app = await setup();
  const timelineModel = app.get('tvsum-timeline').children.at(-1);
  timelineModel.children[1].children[1].click(); await app.flush();
  assert.equal(app.get('tvsum-trace-select').value, 'w000038');
  const select = app.get('tvsum-right-clip'); select.value = '3'; select.dispatch('change'); await app.flush();
  assert.equal(app.get('tvsum-right-video').currentTime, 60);
  assert.equal(app.get('tvsum-frame').src, '/frames/w000020.png');
});

test('left official-reference selection preserves the right method, time, trace and frames', async () => {
  const app = await setup();
  methodRow(app).children[4].children[1].click(); await app.flush();
  app.get('tvsum-right-video').currentTime = 114.75;
  const before = traceCalls(app).length;
  app.get('tvsum-timeline').children[1].children[1].children[1].click(); await app.flush();
  assert.equal(app.get('tvsum-left-video').currentTime, 40);
  assert.equal(app.get('tvsum-right-video').currentTime, 114.75);
  assert.equal(app.get('tvsum-right-clip').value, '1');
  assert.equal(app.get('tvsum-trace-select').value, 'w000038');
  assert.equal(app.get('tvsum-frame').src, '/frames/w000038.png');
  assert.equal(traceCalls(app).length, before);
});

test('a late response cannot overwrite the new clip evidence; loading clears old input frames', async () => {
  const app = await setup(); app.hold();
  methodRow(app).children[4].children[1].click(); await app.flush();
  assert.equal(app.get('tvsum-frame').hidden, true);
  const select = app.get('tvsum-right-clip'); select.value = '3'; select.dispatch('change'); await app.flush();
  app.deferred.get('w000020')(); await app.flush();
  assert.equal(app.get('tvsum-frame').src, '/frames/w000020.png');
  app.deferred.get('w000038')(); await app.flush();
  assert.equal(app.get('tvsum-frame').src, '/frames/w000020.png');
  assert.equal(app.get('tvsum-right-video').currentTime, 60);
});

for (const side of ['left', 'right']) {
  test(`${side} player replays from the selected start and preserves mid-clip pause/resume`, async () => {
    const app = await setup(), video = app.get(`tvsum-${side}-video`), clip = app.page.players.get(side).selected;
    video.currentTime = clip.end; video.paused = false; video.dispatch('timeupdate');
    assert.equal(video.paused, true);
    video.play(); video.dispatch('timeupdate');
    assert.equal(video.currentTime, clip.start); assert.equal(video.paused, false);
    video.currentTime = clip.start + .7; video.pause(); video.play();
    assert.equal(video.currentTime, clip.start + .7);
    video.currentTime = clip.start - .1; video.play();
    assert.equal(video.currentTime, clip.start);
    assert.equal(app.get(`tvsum-${side === 'left' ? 'right' : 'left'}-video`).paused, true);
  });
}

test('manual trace navigation seeks once without reloading another trace recursively', async () => {
  const app = await setup(), select = app.get('tvsum-trace-select');
  const before = traceCalls(app).length;
  select.value = 'w000038'; select.dispatch('change'); await app.flush();
  assert.equal(app.get('tvsum-right-video').currentTime, 114);
  assert.equal(app.get('tvsum-frame').src, '/frames/w000038.png');
  assert.equal(traceCalls(app).length, before + 1);
});
