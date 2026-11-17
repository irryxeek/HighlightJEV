import { formatSeconds as sec, states, valueDimensions } from './model.mjs';

const $ = id => document.getElementById(id);
const state = { index: null, current: null, profile: 'scoring50', scope: 'full50', metric: 'Top5_AP', search: '', right: 'revised_27B', left: 'GT15', gtMode: 'GT15', tab: 'traces', frame: 0, request: 0, traceRequest: 0, viewFrames: [] };
const cache = new Map();
const players = new Map();
function node(tag, className = '', text = '') {
  const el = document.createElement(tag); el.className = className; el.textContent = text; return el;
}
function button(text, action, className = 'tvsum-interval') {
  const el = node('button', className, text); el.type = 'button'; el.addEventListener('click', action); return el;
}
function option(value, label) { const el = node('option', '', label); el.value = value; return el; }
function note(text) { return node('p', 'tvsum-note', text); }
const range = clip => `${sec(clip.start)}–${sec(clip.end)} s`;
const methodLabel = id => state.index.methods.find(m => m.id === id).label;
const metricLabel = () => state.metric === 'Top5_AP' ? 'Top-5 mAP' : state.metric;
const baseline = () => state.index.methods[0].id;
const api = () => state.profile === 'legacy' ? '/api/tvsum/cases' : `/api/tvsum/experiments/${state.profile}/cases`;
const groundTruthOptions = [['GT15', '官方标注均分最高15%'], ['GT_top5', '官方标注均分Top-5'], ['GT50', '官方标注均分最高50%'], ['GT_all', '官方全部标注片段']];
const isGT = id => groundTruthOptions.some(([value]) => value === id);
const methodData = id => isGT(id) ? { id, gt: true, available: Boolean(state.current.ground_truth?.available), top5: state.current.ground_truth?.selections[id] || [] } : state.current.methods[id];
const availableMethod = id => methodData(id)?.available;
const fmt = value => value == null ? '—' : value.toFixed(4);
function showError(error) { $('tvsum-error').textContent = error.message; $('tvsum-error').hidden = false; }
async function json(url) {
  const response = await fetch(url); const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`); return data;
}
function pause() { for (const video of document.querySelectorAll('video')) video.pause(); }
function closeSidebar() {
  $('sidebar').classList.remove('open'); $('tvsum-scrim').hidden = true; $('tvsum-menu').setAttribute('aria-expanded', 'false');
}
function rows() {
  const scope = state.index.scopes.find(s => s.id === state.scope);
  return state.index.cases.filter(r => (scope.video_ids ? scope.video_ids.includes(r.vid) : state.scope === 'all50' || r.scope === state.scope) && r.vid.toLowerCase().includes(state.search.toLowerCase().trim()));
}
function renderList() {
  const filtered = rows(); $('tvsum-count').textContent = `${filtered.length} 个视频`;
  $('tvsum-list').replaceChildren(...filtered.map(row => {
    const el = button('', () => selectVideo(row.vid), `case-item ${state.current?.vid === row.vid ? 'active' : ''}`);
    el.dataset.vid = row.vid; el.setAttribute('aria-current', String(state.current?.vid === row.vid));
    el.append(node('strong', 'case-item-id', row.vid), node('p', 'case-item-meta', `${sec(row.duration)} s · 开发视频`));
    const a = isGT(state.left) ? baseline() : state.left, b = state.right;
    const get = arm => state.metric === 'Top5_AP' ? row.metrics[arm] : row.extended_metrics?.[arm]?.[state.metric];
    el.append(node('p', 'case-item-query', `${metricLabel()} · ${isGT(state.left) ? '基线' : '参照'} ${get(a)?.toFixed(2) ?? '—'} / 查看 ${get(b)?.toFixed(2) ?? '—'}`));
    return el;
  }));
  if (!filtered.length) $('tvsum-list').append(note('没有匹配的视频。'));
}
function renderSummary() {
  const scope = state.index.scopes.find(s => s.id === state.scope);
  $('tvsum-summary').replaceChildren(...state.index.methods.map(method => {
    const metric = scope.metrics[method.id], el = node('div', 'metric-card');
    el.style.setProperty('--method-color', method.color);
    const value = state.metric === 'Top5_AP' ? metric.map : metric[state.metric];
    el.append(node('p', '', method.label), node('strong', '', value == null ? '—' : value.toFixed(2)),
      node('small', '', value == null ? `该指标未覆盖此范围 · ${metric.count}/${metric.denominator}` : `${metricLabel()} · ${metric.count}/${metric.denominator} 视频`));
    el.title = method.description; return el;
  }));
}
function applyFilters() {
  renderList(); const filtered = rows();
  if (!filtered.length) { pause(); state.request++; state.current = null; $('tvsum-detail').hidden = true; return; }
  if (!filtered.some(r => r.vid === state.current?.vid)) selectVideo(filtered[0].vid);
}
async function selectVideo(vid) {
  const ticket = ++state.request; pause(); $('tvsum-loading').hidden = false; $('tvsum-detail').hidden = true; $('tvsum-error').hidden = true;
  try {
    const key = `${state.profile}/${vid}`;
    let row = cache.get(key);
    if (!row) {
      const [record, ground_truth] = await Promise.all([json(`${api()}/${encodeURIComponent(vid)}`), json(`/api/tvsum/experiments/${state.profile}/cases/${encodeURIComponent(vid)}/ground-truth`)]);
      row = { ...record, ground_truth }; cache.set(key, row);
    }
    if (ticket !== state.request) return;
    state.current = row; state.frame = 0; state.viewFrames = row.frames; state.traceRequest++;
    if (!availableMethod(state.right)) state.right = state.index.methods.find(m => availableMethod(m.id)).id;
    if (!availableMethod(state.left)) state.left = baseline();
    const url = new URL(location.href); url.searchParams.set('video', vid); url.searchParams.set('scope', state.scope); url.searchParams.set('experiment', state.profile); history.replaceState(null, '', url);
    $('tvsum-detail').hidden = false; renderCase(); renderList(); closeSidebar();
  } catch (error) { if (ticket === state.request) showError(error); }
  finally { if (ticket === state.request) $('tvsum-loading').hidden = true; }
}
function clips(method, mode) {
  if (!method.available) return [];
  if (method.gt) return method.top5;
  if (mode === 'native' || method.id === baseline()) return method.top5;
  return method.groups.flatMap((g, index) => g.clip_ids.map(id => ({
    clip_id: id, start: id * 2, end: Math.min((id + 1) * 2, state.current.duration),
    reason: g.reason, tier: method.source_bindings.find(b => b.clip_id === id)?.tier, index,
  })));
}
function renderCase() {
  const row = state.current;
  $('tvsum-vid').textContent = row.vid;
  $('tvsum-cohort').textContent = row.experiment?.label || (row.scope === 'new40' ? '固定 40 视频 · 已用于开发' : '旧 val10 · 已完成开发结果复用');
  $('tvsum-query').textContent = row.query;
  $('tvsum-duration').textContent = `${sec(row.duration)} 秒 · ${row.clip_count} 个 2 秒格`;
  for (const side of ['left', 'right']) {
    $( `tvsum-${side}-arm`).replaceChildren(...(side === 'left' ? groundTruthOptions.map(([id, label]) => option(id, label)) : []), ...state.index.methods.map(m => option(m.id, m.label)));
    $(`tvsum-${side}-arm`).value = state[side];
    const video = $(`tvsum-${side}-video`);
    video.src = row.media.url; video.hidden = !row.media.available;
  }
  renderTable(); renderGroundTruth(); renderFrames(); renderPlayers(); renderTimeline();
}
function selectModelClip(clip, arm) {
  state.right = arm; $('tvsum-right-arm').value = arm; $('tvsum-play-mode').value = 'native';
  renderPlayers(['right'], { right: clip }); renderTable();
}
function intervalButton(clip, arm) {
  const gt = state.current.ground_truth?.clips[clip.clip_id];
  return button(range(clip) + (gt ? ` · 标注${gt.mean_score.toFixed(2)}/5` : ''), () => {
    selectModelClip(clip, arm);
    $('tvsum-right-video').scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
}
function renderTable() {
  const tbody = $('tvsum-results-table').querySelector('tbody');
  tbody.replaceChildren(...state.index.methods.map(method => {
    const data = state.current.methods[method.id], tr = node('tr'); tr.dataset.active = String(method.id === state.right);
    const name = node('th', '', method.label); name.scope = 'row'; name.title = method.description; tr.append(name);
    if (!data.available) { const cell = node('td', '', data.reason); cell.colSpan = 5; tr.append(cell); return tr; }
    tr.append(node('td', 'tvsum-score', fmt(data.metric.Top5_AP)), node('td', 'tvsum-score', fmt(data.metric.primary?.mAP15)), node('td', 'tvsum-score', fmt(data.metric.primary?.mAP50)));
    const actual = node('td'); actual.append(...data.top5.map(c => intervalButton(c, method.id))); tr.append(actual);
    const recommended = node('td');
    if (method.id === baseline()) recommended.textContent = '冻结参照评分 / 排序';
    else if (data.traces?.length) recommended.textContent = `${data.traces.length} 条${state.profile === 'verifier40' ? '成对核验' : '窗口评分'} · 详见逐次记录`;
    else if (data.status !== 'complete') recommended.textContent = `${data.status} · 评价保留 B0 回退`;
    else if (!data.groups.length) recommended.textContent = data.notice || '合法弃权 · 评价保留 B0 回退';
    else recommended.textContent = clips(data, 'recommended').map(c => `${range(c)}${c.tier == null ? '' : ` [tier ${c.tier}]`}`).join('；');
    tr.append(recommended); return tr;
  }));
}
function renderPlayers(sides = ['left', 'right'], selected = {}) {
  pause();
  for (const side of sides) {
    const method = methodData(state[side]), mode = $('tvsum-play-mode').value;
    const list = clips(method, mode), select = $(`tvsum-${side}-clip`);
    players.set(side, { clips: list, selected: null, pending: null });
    select.replaceChildren(...list.map((c, i) => option(String(i), `${i + 1} · ${range(c)}${c.mean_score == null ? '' : ` · 标注均分${c.mean_score.toFixed(2)}/5`}${c.tier == null ? '' : ` · tier ${c.tier}（同层并列）`}`)));
    select.disabled = !list.length;
    const video = $(`tvsum-${side}-video`); video.hidden = !method.available || !state.current.media.available || !list.length;
    $(`tvsum-${side}-note`).textContent = method.gt ? '由官方20人评分确定的参考区间；相邻入选2秒片段已合并。没有将这些参考提供给模型。' : !method.available ? method.reason : !list.length ? '没有模型推荐；评价使用冻结 B0 回退。' :
      method.id === baseline() ? '本批次冻结参照；不是数据集GT。' :
        mode === 'native' ? '本播放器按保存的评价 Top-5 选片；不等于模型推荐列表。' : '模型原始推荐；同 tier 不表示严格先后优劣。';
    if (list.length) seek(side, selected[side] || list[0]);
    else if (side === 'right') renderEvidence();
  }
}
function seek(side, clip, refreshEvidence = true) {
  const video = $(`tvsum-${side}-video`), player = players.get(side); if (!clip || !player) return;
  pause(); player.selected = clip;
  const index = player.clips.findIndex(c => c.clip_id === clip.clip_id); if (index >= 0) $(`tvsum-${side}-clip`).value = String(index);
  if (video.readyState) video.currentTime = clip.start; else player.pending = clip.start;
  if (side === 'left' && isGT(state.left)) renderGroundTruthDetail(clip);
  if (side === 'right') {
    if (refreshEvidence) renderEvidence();
    const group = state.current.methods[state.right].groups?.find(g => g.clip_ids.includes(clip.clip_id));
    const frameId = group?.frame_ids?.[0]; if (frameId) focusFrame(frameId);
  }
}

function showGroundTruth(mode, clip) {
  state.gtMode = mode; state.left = mode;
  $('tvsum-gt-mode').value = mode; $('tvsum-left-arm').value = mode;
  renderGroundTruth(); renderPlayers(['left'], { left: clip }); renderList();
  renderTimeline();
  $('tvsum-left-video').scrollIntoView({ behavior: 'smooth', block: 'center' });
}
function renderGroundTruth() {
  const gt = state.current.ground_truth;
  $('tvsum-gt-description').textContent = `${gt.title ? `视频标题：${gt.title}。` : ''}官方20名标注者按1–5分评价片段重要性。下面为实验使用的2秒标注副本，参考区间由评分导出；不是唯一的人工高光起止区间。`;
  $('tvsum-gt-mode').value = state.gtMode;
  const selected = new Set((gt.selections[state.gtMode] || []).flatMap(c => c.clip_ids || [c.clip_id]));
  $('tvsum-gt-chart').replaceChildren(...gt.clips.map(clip => {
    const bar = button('', () => showGroundTruth('GT_all', clip), 'tvsum-gt-bar');
    bar.style.height = `${Math.max(3, clip.mean_score / 5 * 100)}%`; bar.dataset.selected = String(selected.has(clip.clip_id));
    bar.title = `${range(clip)} · 官方20人均分 ${clip.mean_score.toFixed(2)}/5`; bar.setAttribute('aria-label', bar.title); return bar;
  }));
  $('tvsum-gt-end').textContent = `${sec(gt.duration)} 秒`;
  const list = gt.selections[state.gtMode] || [];
  $('tvsum-gt-intervals').replaceChildren(...list.map(clip => button(`${range(clip)} · ${clip.mean_score.toFixed(2)}/5`, () => showGroundTruth(state.gtMode, clip))));
  $('tvsum-gt-source').textContent = `${gt.explanation} ${gt.derivation} 来源：${gt.source.annotation_release}；SHA256：${gt.source.sha256}。原始文件：${gt.source.path}`;
}
function renderGroundTruthDetail(clip) {
  const ids = clip.clip_ids || [clip.clip_id];
  if (ids.length === 1) {
    const item = state.current.ground_truth.clips[ids[0]];
    $('tvsum-gt-detail').textContent = `${range(item)} · 官方20人均分 ${item.mean_score.toFixed(2)}/5，标准差 ${item.std.toFixed(2)}。原始20人评分：${item.ratings.join('、')}。`;
  } else $('tvsum-gt-detail').textContent = `${range(clip)} · 合并了${ids.length}个相邻2秒标注格，平均重要性 ${clip.mean_score.toFixed(2)}/5。点击上方任一柱形，可查看单格的20人原始评分。`;
}
function renderTimeline() {
  const references = [
    ['GT_top5', '官方参考 · Top-5', '#996d24'],
    ['GT15', '官方参考 · 最高15%', '#b78938'],
    ['GT50', '官方参考 · 最高50%', '#c6a56b'],
  ].map(([mode, label, color]) => {
    const row = node('div', 'tvsum-track-row tvsum-reference-row');
    row.dataset.reference = mode; row.dataset.active = String(state.left === mode);
    row.append(node('span', '', label));
    const track = node('div', 'tvsum-track'); track.style.setProperty('--method-color', color);
    track.setAttribute('role', 'group'); track.setAttribute('aria-label', `${label}，点击片段在左侧播放`);
    for (const clip of state.current.ground_truth.selections[mode]) {
      const mark = button('', () => showGroundTruth(mode, clip));
      mark.style.left = `${100 * clip.start / state.current.duration}%`;
      mark.style.width = `${100 * (clip.end - clip.start) / state.current.duration}%`;
      mark.dataset.start = String(clip.start); mark.dataset.end = String(clip.end);
      mark.title = `${label} · ${range(clip)} · 官方均分${clip.mean_score.toFixed(2)}/5 · 左侧播放`;
      mark.setAttribute('aria-label', mark.title); track.append(mark);
    }
    row.append(track); return row;
  });
  const models = state.index.methods.map(method => {
    const data = state.current.methods[method.id], row = node('div', 'tvsum-track-row'); row.append(node('span', '', method.label));
    const track = node('div', 'tvsum-track'); track.style.setProperty('--method-color', method.color);
    if (!data.available) track.append(node('span', 'tvsum-track-empty', '未运行'));
    else data.top5.forEach(clip => {
      const mark = button('', () => selectModelClip(clip, method.id));
      mark.style.left = `${100 * clip.start / state.current.duration}%`; mark.style.width = `${100 * (clip.end - clip.start) / state.current.duration}%`;
      mark.title = `${method.label} · ${range(clip)}`; mark.setAttribute('aria-label', mark.title); track.append(mark);
    });
    row.append(track); return row;
  });
  $('tvsum-timeline').replaceChildren(...references, ...models);
}
function focusFrame(id) {
  let index = state.viewFrames.findIndex(f => f.id === id);
  if (index < 0) { index = state.current.frames.findIndex(f => f.id === id); if (index < 0) return; state.viewFrames = state.current.frames; renderFrames(); }
  state.frame = index; renderFrame();
}
function renderFrames() {
  const row = state.current; $('tvsum-frame-count').textContent = `${state.viewFrames.length} 帧${state.viewFrames === row.frames ? ' · 冻结输入缓存' : ' · 当前调用实际输入'}`;
  $('tvsum-frame').hidden = !state.viewFrames.length;
  if (!state.viewFrames.length) $('tvsum-frame-caption').textContent = '请选择右侧“逐次记录”中的一个窗口，查看本次实际输入帧。';
  $('tvsum-frames').replaceChildren(...state.viewFrames.map((frame, i) => {
    const el = button('', () => { state.frame = i; renderFrame(); }, 'tvsum-thumb'); el.dataset.frameId = frame.id;
    const img = node('img'); img.src = frame.url; img.alt = `${frame.id}，${sec(frame.pts)}秒`; img.loading = 'lazy';
    el.append(img, node('span', '', `${frame.id} · ${sec(frame.pts)} s`)); return el;
  })); renderFrame();
}
function renderFrame() {
  const frame = state.viewFrames[state.frame]; if (!frame) return;
  $('tvsum-frame').src = frame.url; $('tvsum-frame').alt = `原输入 ${frame.id}，真实 PTS ${sec(frame.pts, 6)}秒`;
  $('tvsum-frame-caption').textContent = `${frame.id} · 真实 PTS ${sec(frame.pts, 6)} s · 源帧 ${frame.source_frame_id} · 原输入像素`;
  for (const thumb of $('tvsum-frames').children) thumb.setAttribute('aria-current', String(thumb.dataset.frameId === frame.id));
}
function refs(card, frames = [], facts = []) {
  const wrap = node('div', 'tvsum-source-refs', '来源引用：');
  for (const id of frames) wrap.append(button(id, () => focusFrame(id)));
  for (const id of facts) wrap.append(button(id, () => {
    const fact = state.current.methods[state.right].bank?.facts.find(f => f.id === id);
    if (fact?.frame_ids[0]) focusFrame(fact.frame_ids[0]);
    const target = [...document.querySelectorAll('[data-fact-id]')].find(el => el.dataset.factId === id); target?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }));
  if (!frames.length && !facts.length) wrap.append(node('span', '', '未提供'));
  card.append(wrap);
}
function factCard(fact, included = true) {
  const card = node('article', 'tvsum-evidence-card'); card.dataset.factId = fact.id;
  card.append(node('h4', '', `${fact.id} · ${fact.event_family}${included ? '' : ' · 未读入本组'}`), node('p', '', fact.text),
    note(`${fact.visibility} · 观察 PTS ${sec(fact.pts[0], 4)}–${sec(fact.pts.at(-1), 4)} s`));
  if (fact.missing_evidence) card.append(note(`缺失证据：${fact.missing_evidence}`));
  refs(card, fact.frame_ids); return card;
}
function rawDetails(label, value, open = false) {
  const el = node('details'); el.open = open; el.append(node('summary', '', label), node('pre', '', typeof value === 'string' ? value : JSON.stringify(value, null, 2))); return el;
}
function renderEvidence() {
  state.traceRequest++;
  state.viewFrames = state.current.frames; state.frame = 0; renderFrames();
  const data = state.current.methods[state.right], target = $('tvsum-evidence-content');
  $('tvsum-evidence-title').textContent = `${methodLabel(state.right)} · 判断依据`;
  const tabs = [['traces', '逐次记录'], ['reasons', '选片理由'], ['facts', '实际输入事实'], ['values', '价值证据'], ['bank', '完整事实库'], ['raw', '原始记录']];
  $('tvsum-tabs').replaceChildren(...tabs.map(([key, label]) => {
    const el = button(label, () => { state.tab = key; renderEvidence(); }, `tab ${state.tab === key ? 'active' : ''}`);
    el.setAttribute('role', 'tab'); el.setAttribute('aria-selected', String(state.tab === key)); return el;
  }));
  target.replaceChildren();
  if (!data.available) { target.append(note(data.reason)); return; }
  if (data.notice) target.append(note(data.notice));
  if (state.tab === 'traces') {
    if (!data.traces?.length) { target.append(note('本条件没有在此批次展开逐次调用；请查看原始记录或实际输入事实。')); return; }
    const select = node('select', 'tvsum-trace-select'); select.id = 'tvsum-trace-select'; select.setAttribute('aria-label', '选择一次模型调用');
    select.replaceChildren(...data.traces.map(t => option(t.id, t.title)));
    const selectedClip = players.get('right')?.selected;
    const matching = data.traces.find(t => t.interval && selectedClip && t.interval[0] <= selectedClip.start && t.interval[1] > selectedClip.start);
    if (matching) select.value = matching.id;
    const body = node('div'); body.id = 'tvsum-trace-body'; target.append(select, body);
    select.addEventListener('change', () => loadTrace(select.value, body, true));
    loadTrace(select.value, body); return;
  }
  if (state.tab === 'raw') {
    if (state.right === baseline()) { target.append(note('本页复用冻结参照分数与已完成评价。'), rawDetails('冻结分数与评价', { scores: data.scores, metric: data.metric }, true)); return; }
    target.append(rawDetails('原始模型响应', data.raw_text, true), rawDetails('实际发送的提示与输出契约', data.request), rawDetails('完整记录（含原文、去重、来源与耗时）', data.record), rawDetails('原始产物来源与哈希', { run: data.source_run, sha256: data.record_sha256, sources: state.current.provenance })); return;
  }
  if (state.tab === 'reasons') {
    if (!data.groups.length) target.append(note(state.right === 'B0' ? 'B0 为密集评分基线，没有本轮模型推荐理由。' : data.fallback ? '本条弃权或无效，评价使用 B0 回退；没有伪造推荐。' : '未保存推荐理由。'));
    data.groups.forEach((g, i) => {
      const card = node('article', 'tvsum-evidence-card'), tiers = data.source_bindings.filter(b => g.clip_ids.includes(b.clip_id)).map(b => b.tier);
      card.append(node('h4', '', `建议 ${i + 1} · ${g.clip_ids.map(id => range({ start: 2 * id, end: Math.min(2 * (id + 1), state.current.duration) })).join('、')}${tiers.length ? ` · tier ${[...new Set(tiers)].join('/')}` : ''}`), node('p', '', g.reason));
      refs(card, g.frame_ids, g.fact_ids); target.append(card);
    });
    if (data.missing_evidence) target.append(note(`模型报告的缺失证据：${data.missing_evidence}`)); return;
  }
  if (state.tab === 'facts') {
    if (data.background) { target.append(node('h4', '', '本次窗口评分使用的视频背景'), node('p', '', data.background), note('背景为先前模型生成的全片概述，不是逐帧事实库，也不是数据集GT。')); return; }
    if (!data.facts.length && data.fact_memory) { target.append(rawDetails('实际输入的事实文本（逐次输入见记录）', data.fact_memory, true)); return; }
    if (!data.facts.length) { target.append(note(`${methodLabel(state.right)} 不读取文本事实记忆；模型可见的输入帧仍在左侧。`)); return; }
    target.append(note(`本组实际读入 ${data.facts.length} 条事实。点击来源引用定位旧输入帧；事实文本来自模型。`));
    target.append(...data.facts.map(f => factCard(f)));
    target.append(rawDetails('实际装入的事实文本', data.fact_memory), rawDetails('读取 / 装箱记录', data.read_audit)); return;
  }
  if (state.tab === 'values') {
    if (!data.value_memory) { target.append(note(state.profile === 'verifier40' ? '本组没有读取价值记忆库。V15的逐题价值判断在“逐次记录”中，包含invalid原始输出。' : '本组没有读取价值记忆库；窗口评分组的价值规则见逐次记录或原始产物。')); return; }
    target.append(note(`实际装入提示的价值记录共 ${data.values.length} 条；supported 是模型假设。完整实际输入文本见下方。`));
    for (const [dim, label] of valueDimensions) {
      const values = data.values.filter(v => v.dimension === dim); target.append(node('h4', 'tvsum-dimension-heading', `${label} · ${dim} · ${values.length} 条`));
      if (!values.length) target.append(note('该维度没有记录装入当前提示，不能据此判定视频没有此类价值。'));
      for (const value of values) {
        const card = node('article', 'tvsum-evidence-card'), status = states[value.state] || { label: value.state, tone: 'slate' };
        card.append(node('h4', '', value.id), node('span', `pill ${status.tone}`, status.label), node('p', '', value.why_watch || '未提供观看理由'));
        if (value.missing_evidence) card.append(note(`缺失证据：${value.missing_evidence}`));
        refs(card, [], value.source_fact_ids); target.append(card);
      }
    }
    target.append(rawDetails('实际装入的价值文本', data.value_memory)); return;
  }
  if (!data.bank) { target.append(note('本组没有文本记忆库输入。')); return; }
  const ids = new Set(data.fact_ids || []); target.append(note('完整事实库供来源审查；标为“未读入本组”的条目没有提供给本组选择器。'));
  target.append(...data.bank.facts.map(f => factCard(f, ids.has(f.id))));
}

async function loadTrace(id, body, seekInterval = false) {
  const ticket = ++state.traceRequest, profile = state.profile, vid = state.current.vid, arm = state.right;
  state.viewFrames = state.current.frames; state.frame = 0; renderFrames();
  body.replaceChildren(note('正在核对已保存的调用记录…'));
  try {
    const data = await json(`${api()}/${encodeURIComponent(vid)}/traces/${encodeURIComponent(arm)}/${encodeURIComponent(id)}`);
    if (ticket !== state.traceRequest || !body.isConnected || profile !== state.profile || vid !== state.current?.vid || arm !== state.right) return;
    body.replaceChildren();
    if (data.frames?.length) { state.viewFrames = data.frames; state.frame = 0; renderFrames(); }
    if (data.notice) body.append(note(data.notice));
    const trace = data.trace;
    if (trace.pair) {
      const output = trace.output, action = trace.action;
      body.append(node('div', 'tvsum-trace-status', `${output.technical_status} · ${action.accepted ? '已接受替换' : '保留原候选'} · ${action.reason}`));
      for (const side of ['A', 'B']) {
        const candidate = trace.pair[side], panel = node('article', 'tvsum-evidence-card');
        panel.append(node('h4', '', `${side} · ${range({ start: candidate.interval[0], end: candidate.interval[1] })}${trace.pair.base_side === side ? ' · 原F候选' : ' · 替代候选'}`));
        panel.append(button('定位此片段', () => seek('right', { clip_id: candidate.clip_id, start: candidate.interval[0], end: candidate.interval[1] }, false)));
        const verdict = output.technical_status === 'complete' ? output.parsed?.[side] : null;
        if (verdict) {
          panel.append(node('p', '', verdict.observation || ''), note(`事件：${verdict.state} · 贡献：${verdict.contribution}`), node('p', '', verdict.why || ''));
          refs(panel, verdict.frames || [], verdict.facts || []);
          for (const [question, answer] of Object.entries(verdict.q || {})) {
            const questionRow = node('div', 'tvsum-question');
            questionRow.append(node('strong', '', `${question} · ${{ s: '支持', c: '反证', u: '证据不足', n: '不适用' }[answer[0]] || answer[0]}`), node('span', '', answer[2] || ''));
            refs(questionRow, answer[1] || []); panel.append(questionRow);
          }
        } else panel.append(note('该响应未通过原实验契约。原始内容保留在下方，未作为有效判断展示。'));
        body.append(panel);
      }
      body.append(rawDetails('本次实际输入事实', trace.pair.F), rawDetails('冻结聚合判断与最终替换动作', trace));
    } else {
      if (seekInterval) {
        seek('right', { clip_id: -1, start: trace.interval[0], end: trace.interval[1] }, false);
        $('tvsum-right-note').textContent = `正在查看本次评分窗口 ${range({ start: trace.interval[0], end: trace.interval[1] })}；重新选择上方区间可返回评价Top-5。`;
      }
      body.append(node('div', 'tvsum-trace-status', `${range({ start: trace.interval[0], end: trace.interval[1] })} · 保存的Yes概率 ${trace.score.toPrecision(7)}${data.record?.generated_text ? ` · 输出 ${data.record.generated_text}` : ''}`));
      if (data.background) body.append(rawDetails('本次实际使用的视频背景', data.background));
    }
    if (data.record) body.append(rawDetails('原始模型响应与概率 / 错误', data.record, trace.output?.technical_status !== 'complete'));
    if (data.request) body.append(rawDetails(state.profile === 'scoring50' ? '冻结提示模板与本次输入（含背景）' : '实际发送的提示与契约', data.request));
    body.append(rawDetails('来源与校验', { source: data.source_path, sha256: data.record_sha256, original_receipt_bound: data.original_receipt_bound, notice: data.notice }));
  } catch (error) { if (ticket === state.traceRequest && body.isConnected) body.replaceChildren(note(`无法读取记录：${error.message}`)); }
}

async function loadExperiment(profile, initial = false) {
  pause(); state.request++; state.traceRequest++; state.current = null;
  $('tvsum-detail').hidden = true; $('tvsum-loading').hidden = false; $('tvsum-error').hidden = true;
  state.profile = profile;
  const entry = state.catalog.experiments.find(e => e.id === profile);
  const incoming = await json(api());
  if (profile !== state.profile) return;
  state.index = incoming;
  state.left = 'GT15'; state.gtMode = 'GT15'; state.right = entry.right; state.scope = entry.default_scope;
  state.tab = profile === 'memory40' ? 'facts' : profile === 'legacy' ? 'reasons' : 'traces';
  $('tvsum-play-mode').value = 'native';
  $('tvsum-play-mode').querySelector('option[value="recommended"]').disabled = ['scoring50', 'verifier40'].includes(profile);
  state.search = ''; $('tvsum-search').value = '';
  const params = new URL(location.href).searchParams;
  if (initial && state.index.scopes.some(s => s.id === params.get('scope'))) state.scope = params.get('scope');
  if (initial && ['Top5_AP', 'mAP15', 'mAP50'].includes(params.get('metric'))) state.metric = params.get('metric');
  $('tvsum-experiment').value = profile;
  $('tvsum-model').textContent = entry.model;
  $('tvsum-date').textContent = entry.date;
  $('tvsum-description').textContent = state.index.description || '历史稀疏记忆读取策略对照。';
  $('tvsum-metric-note').textContent = state.index.metric_note || '历史批次仅报告UMT Top-5 mAP；未覆盖的补充指标显示为空，不混算样本范围。';
  $('tvsum-metric').value = state.metric;
  $('tvsum-scope').replaceChildren(...state.index.scopes.map(s => option(s.id, s.label || `${s.count} 视频 · ${s.id}`)));
  $('tvsum-scope').value = state.scope; renderSummary(); renderList();
  const wanted = initial ? params.get('video') : null;
  await selectVideo(rows().find(r => r.vid === wanted)?.vid || rows()[0].vid);
}

for (const side of ['left', 'right']) {
  const video = $(`tvsum-${side}-video`);
  video.addEventListener('loadedmetadata', () => {
    const p = players.get(side); if (p?.pending != null) { video.currentTime = p.pending; p.pending = null; }
  });
  video.addEventListener('play', () => {
    const clip = players.get(side)?.selected;
    if (clip && (video.currentTime < clip.start || video.currentTime >= clip.end - .03)) video.currentTime = clip.start;
    $(`tvsum-${side === 'left' ? 'right' : 'left'}-video`).pause();
  });
  video.addEventListener('timeupdate', () => {
    const clip = players.get(side)?.selected;
    if (clip && !video.paused && video.currentTime >= clip.end - .03) { video.pause(); video.currentTime = clip.end; }
  });
  video.addEventListener('error', () => { if (video.currentSrc) $(`tvsum-${side}-note`).textContent = '原视频暂不可播放；仍可查看冻结输入帧与记录。'; });
  $(`tvsum-${side}-clip`).addEventListener('change', event => seek(side, players.get(side).clips[Number(event.target.value)]));
  $(`tvsum-${side}-arm`).addEventListener('change', event => {
    state[side] = event.target.value;
    if (side === 'left' && isGT(state.left)) { state.gtMode = state.left; renderGroundTruth(); }
    if (side === 'left') renderTimeline();
    renderPlayers([side]); renderList(); if (side === 'right') renderTable();
  });
}
$('tvsum-play-mode').addEventListener('change', () => renderPlayers());
$('tvsum-gt-mode').addEventListener('change', event => showGroundTruth(event.target.value));
$('tvsum-scope').addEventListener('change', event => { state.scope = event.target.value; renderSummary(); applyFilters(); });
$('tvsum-experiment').addEventListener('change', event => { loadExperiment(event.target.value).catch(error => { $('tvsum-loading').hidden = true; showError(error); }); });
$('tvsum-metric').addEventListener('change', event => {
  state.metric = event.target.value; renderSummary(); renderList();
  const url = new URL(location.href); url.searchParams.set('metric', state.metric); history.replaceState(null, '', url);
});
$('tvsum-search').addEventListener('input', event => { state.search = event.target.value; applyFilters(); });
$('tvsum-menu').addEventListener('click', () => { const open = $('sidebar').classList.toggle('open'); $('tvsum-scrim').hidden = !open; $('tvsum-menu').setAttribute('aria-expanded', String(open)); });
$('tvsum-scrim').addEventListener('click', closeSidebar);
$('tvsum-download').addEventListener('click', () => {
  const blob = new Blob([JSON.stringify(state.current, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob), link = node('a'); link.href = url; link.download = `tvsum_${state.current.vid}.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
window.addEventListener('pagehide', pause);
try {
  state.catalog = await json('/api/tvsum/experiments');
  const params = new URL(location.href).searchParams;
  $('tvsum-experiment').replaceChildren(...state.catalog.experiments.map(p => option(p.id, p.label)));
  const profile = state.catalog.experiments.some(p => p.id === params.get('experiment')) ? params.get('experiment') : state.catalog.default;
  await loadExperiment(profile, true);
} catch (error) { $('tvsum-loading').hidden = true; showError(error); }
