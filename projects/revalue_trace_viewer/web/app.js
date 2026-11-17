import { verdicts, states, regions, valueDimensions, comparisonFilters, filterCases, evidenceFrames, formatSeconds as sec, timelineDomain, contractExplanation } from './model.mjs';
import { VideoComparison } from './video.mjs';

const $ = id => document.getElementById(id);
const state = {
  index: null, filtered: [], filter: 'all', arm: 'all', comparison: 'all', query: '', current: null, tab: 'facts', rawTab: 'response',
  frame: 0, region: 'all', highlights: new Set(), facts: new Set(), focusLabel: '',
  fullTimeline: false, showGT: false, showVideos: false, playing: null, request: 0, toastTimer: null, refreshing: false,
};
const cache = new Map();
const tabs = [['facts', '可见事实'], ['judgments', '相关性与边界'], ['values', '价值维度'], ['raw', '原始记录']];
const videoComparison = new VideoComparison($('video-comparison'), rank => {
  const current = state.current;
  const next = state.index.cases.find(r => r.qid === current.qid && r.candidate_rank === rank && r.arm === current.arm);
  if (!next) { toast('这个预测区间不在当前查看清单内。'); return; }
  state.filter = 'all'; state.comparison = 'all'; renderSummary();
  state.filtered = filterCases(state.index.cases, state.query, state.filter, state.arm, state.comparison);
  selectCase(next.id);
});

function node(tag, className = '', text = '') {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== '') element.textContent = text;
  return element;
}
function button(text, className, action) {
  const element = node('button', className, text);
  element.type = 'button';
  if (action) element.addEventListener('click', action);
  return element;
}
function pill(name, table = states) {
  const entry = table[name] || { label: name || '未保存', tone: 'slate' };
  const element = node('span', `pill ${entry.tone}`, entry.label);
  element.title = name || '';
  return element;
}
function toast(message) {
  clearTimeout(state.toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  state.toastTimer = setTimeout(() => { $('toast').hidden = true; }, 4200);
}
async function requestJSON(url) {
  const response = await fetch(url);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `HTTP ${response.status}`);
  return value;
}

function renderSummary() {
  const { primary, cases, queries } = state.index;
  const total = cases.length;
  const progress = state.index.progress;
  const metricData = progress ? [
    ['本轮 query / 候选', `${queries.length} / ${state.index.candidate_count}`, '', '◫', ''],
    ['已返回 / 全部判断', `${progress.finished} / ${total}`, '', '↗', ''],
    ['通过输出契约', progress.valid, '次', '✓', 'teal'],
    ['引用 / 契约无效', progress.invalid, '次', '!', 'red'],
  ] : [
    ['候选区间', total, '条', '◫', ''],
    ['通过输出契约', total - primary.technical_or_unattempted, '条', '✓', 'teal'],
    ['引用 / 契约无效', primary.technical_or_unattempted, '条', '!', 'red'],
    ['查看新增模型调用', 0, '次', '↗', 'teal'],
  ];
  $('metrics').replaceChildren(...metricData.map(([label, value, unit, symbol, tone]) => {
    const card = node('div', `metric-card ${tone}`);
    const copy = node('div');
    copy.append(node('p', '', label));
    const number = node('strong', '', String(value));
    number.append(node('small', '', unit));
    copy.append(number); card.append(copy, node('span', 'metric-symbol', symbol));
    return card;
  }));
  const visibleVerdicts = Object.entries(verdicts).filter(([key]) => state.index.live || ['flagged', 'supported', 'insufficient', 'invalid'].includes(key));
  const counts = Object.fromEntries(Object.keys(verdicts).map(key => [key, cases.filter(c => c.verdict === key && (state.arm === 'all' || c.arm === state.arm)).length]));
  const armTotal = cases.filter(c => state.arm === 'all' || c.arm === state.arm).length;
  $('filters').replaceChildren(...[['all', '全部', armTotal], ...visibleVerdicts.map(([key, value]) => [key, value.label, counts[key]])].map(([key, label, count]) => {
    const item = button(label, `filter-chip ${state.filter === key ? 'active' : ''}`, () => {
      state.filter = key; renderSummary(); applyFilters();
    });
    item.setAttribute('aria-pressed', String(state.filter === key));
    item.append(node('span', '', String(count)));
    return item;
  }));
  const empty = queries.filter(q => q.baseline_no_valid_interval);
  $('cohort-note').textContent = `${queries.length} 条 query · ${queries.length - empty.length} 条有候选 · ${empty.length} 条 Base 空预测`;
  $('cohort-note').title = empty.length ? `Base 空预测 QID：${empty.map(q => q.qid).join('、')}；不计为 verifier 发现的反例。` : '';
  $('run-model').textContent = state.index.model;
  $('run-version').textContent = state.index.live ? 'Q / Q+V' : 'v1.1';
  $('run-date-value').textContent = state.index.run_id.match(/\d{4}-\d{2}-\d{2}/)?.[0] || '—';
  $('run-status').textContent = state.index.live ? `${state.index.terminal_confirmed ? '推理已结束' : '实验进行中'} · 只读` : '已完成实验 · 只读';
  if (state.index.live) {
    $('page-description').textContent = `原清单前 ${queries.length} 条 query · Q 与 Q+V 对照 · 每 15 秒读取新记录`;
    $('run-date-label').textContent = '当前运行';
  }
  $('arm-filters').hidden = !state.index.live;
  $('arm-filters').replaceChildren(...(state.index.live ? [['all', '两组'], ['Q', 'Q'], ['QV', 'Q+V']].map(([key, label]) => {
    const b = button(label, `filter-chip ${state.arm === key ? 'active' : ''}`, () => { state.arm = key; renderSummary(); applyFilters(); });
    b.setAttribute('aria-pressed', String(state.arm === key)); return b;
  }) : []));
  renderDirectComparison();
}

const outcomeLabels = {
  caught: ['原负样本 · 已检出', 'teal'], missed: ['原负样本 · 未检出', 'amber'],
  false_alarm: ['原正样本 · 被误报', 'red'], unflagged_positive: ['原正样本 · 未报警', 'slate'],
};
const rate = value => value == null ? '—' : `${(value * 100).toFixed(2)}%`;
function comparisonBadge(comparison) {
  const [label, tone] = outcomeLabels[comparison.outcome];
  return node('span', `pill ${tone}`, label);
}
function selectComparison(arm, filter) {
  state.arm = arm; state.comparison = filter; state.filter = 'all'; state.query = ''; $('search').value = '';
  renderSummary(); applyFilters();
  if (window.innerWidth <= 720) {
    $('sidebar').classList.add('open'); $('sidebar-scrim').hidden = false;
    $('menu-button').setAttribute('aria-expanded', 'true');
  }
}
function renderDirectComparison() {
  const summary = state.index.direct_comparison, enabled = Boolean(summary && state.showGT);
  $('show-comparison').disabled = !summary; $('show-comparison').checked = enabled;
  $('comparison-content').hidden = !enabled;
  $('comparison-filter-label').hidden = !enabled;
  $('comparison-intro').textContent = summary
    ? '以已保存的最大 GT IoU < 0.5 定义原负样本；这里只衡量检错，候选区间没有被修正。'
    : '完成推理并取得冻结评价后可查看；当前不提供正负样本判定。';
  if (!enabled) return;
  $('comparison-filter').replaceChildren(...comparisonFilters.map(([key, label]) => {
    const option = node('option', '', label); option.value = key; option.selected = state.comparison === key; return option;
  }));
  const { baseline: b, arms } = summary, target = $('comparison-content');
  const overview = node('div', 'comparison-baseline');
  overview.append(node('strong', '', `原 Direct：${b.candidates} 个候选`),
    node('span', '', `原负样本 ${b.negatives} · 原正样本 ${b.positives}`),
    node('span', '', `${b.queries} 条 query · ${b.no_candidate_queries} 条没有候选`));
  const wrap = node('div', 'comparison-table-wrap'), table = node('table', 'comparison-table');
  table.setAttribute('aria-label', '固定清单的Direct和Verifier检错对照');
  const head = node('thead'), header = node('tr');
  ['条件', '原负样本', '检出', '未检出', '原正样本误报', '检错召回', '报警精确率'].forEach(t => header.append(node('th', '', t)));
  head.append(header); const body = node('tbody'), original = node('tr', 'baseline-row');
  ['Direct 原预测', String(b.negatives), '未做核查', '—', '—', '—', '—'].forEach(t => original.append(node('td', '', t)));
  body.append(original);
  Object.entries(arms).forEach(([arm, s]) => {
    const tr = node('tr', state.arm === arm ? 'selected-arm' : ''); tr.dataset.comparisonArm = arm;
    tr.append(node('th', '', arm === 'QV' ? '+ Q+V 验证' : arm === 'Q' ? '+ Q 验证' : '+ Verifier'));
    tr.append(node('td', '', String(s.negatives)));
    [[s.caught, 'caught'], [s.missed, 'missed'], [`${s.false_alarm} / ${s.positives}`, 'false_alarm']].forEach(([text, filter]) => {
      const td = node('td'), link = button(String(text), `comparison-number ${filter}`, () => selectComparison(arm, filter));
      link.dataset.comparisonFilter = filter; link.dataset.arm = arm;
      link.title = '查看此类全部样本；重置搜索与结果筛选'; td.append(link);
      if (filter === 'missed') td.append(node('small', '', `支持 ${s.negative_supported} / 不足 ${s.negative_insufficient} / 无效等 ${s.negative_unavailable}`));
      tr.append(td);
    });
    tr.append(node('td', '', rate(s.recall)), node('td', '', rate(s.precision))); body.append(tr);
  });
  table.append(head, body); wrap.append(table);
  target.replaceChildren(overview, wrap,
    node('p', 'comparison-note', '点击数字查看案例。统计始终使用当前完整实验清单，搜索不改变分母；Q 与 Q+V 各自计算，原候选不重复计数。'),
    node('p', 'comparison-boundary', '“检出”仅指对原负样本明确报警；证据不足、无效或未运行均不算检出。低 IoU 是错误代理，尚非人工语义裁决。未执行删除、重排或边界修正，不能把检错召回当作 grounding 精度提升。'));
}

function renderCaseComparison() {
  const row = state.current, c = row.comparison, target = $('case-comparison');
  target.hidden = !(state.showGT && c);
  if (target.hidden) return;
  const head = node('div', 'case-comparison-heading');
  head.append(node('h3', '', '本候选：原预测 → 核查结果'), comparisonBadge(c));
  const grid = node('div', 'case-comparison-grid');
  const explanations = {
    caught: '发现了原 Direct 的低 IoU 候选；原区间仍未修正。',
    missed: row.evaluation.verdict === 'supported' ? '原候选低 IoU，verifier 仍判支持，本条未检出。' : row.evaluation.verdict === 'insufficient' ? '原候选低 IoU，verifier 仅报告证据不足，本条未检出。' : '原候选低 IoU，未取得有效报警，本条保留为未检出。',
    false_alarm: '原候选达到 IoU 门槛，却被 verifier 报警；计入代理误报。',
    unflagged_positive: '原候选达到 IoU 门槛且未报警；不代表已核实全部语义条件。',
  };
  const interval = `[${sec(row.window[0])}, ${sec(row.window[1])}) s`;
  [
    ['01 · Direct 原预测', interval, `最大 GT IoU ${c.iou.toFixed(4)} · ${c.base_class === 'negative' ? '原负样本' : '原正样本'}（代理）`],
    [`02 · ${row.arm === 'QV' ? 'Q+V' : row.arm || 'Verifier'} 核查`, verdicts[row.evaluation.verdict]?.label || row.evaluation.verdict, explanations[c.outcome]],
    ['03 · 定位输出', '区间未修改', `仍为 ${interval}；本轮只增加核查判断。`],
  ].forEach(([label, value, detail]) => {
    const card = node('div', 'case-comparison-cell');
    card.append(node('span', '', label), node('strong', '', value), node('p', '', detail)); grid.append(card);
  });
  const gt = (row.evaluation.gt_windows || []).map(([a, b]) => `[${sec(a)}, ${sec(b)}] s`).join('、') || '无保存区间';
  target.replaceChildren(head, grid, node('p', 'comparison-gt', `标注 GT：${gt}。时间轴已提供全片对照；下方画面仍为当时输入帧。`));
}

function renderList() {
  $('list-count').textContent = `${state.filtered.length} ${state.index.live ? '次判断' : '个候选'}`;
  if (!state.filtered.length) {
    $('case-list').replaceChildren(node('p', 'empty-list', '没有找到匹配样本。试试其他关键词或结果筛选。'));
    return;
  }
  $('case-list').replaceChildren(...state.filtered.map(row => {
    const item = button('', `case-item ${state.current?.id === row.id ? 'active' : ''}`, () => selectCase(row.id));
    item.dataset.caseId = row.id;
    item.setAttribute('aria-current', String(state.current?.id === row.id));
    item.setAttribute('aria-label', `QID ${row.qid}，候选 ${row.candidate_rank}，${verdicts[row.verdict]?.label || row.verdict}`);
    const header = node('div', 'case-item-top');
    header.append(node('span', 'case-item-id', `QID ${row.qid}${row.arm ? ` · ${row.arm === 'QV' ? 'Q+V' : 'Q'}` : ''}`), pill(row.verdict, verdicts));
    const meta = node('div', 'case-item-meta');
    meta.append(node('span', '', `${sec(row.window[0])} – ${sec(row.window[1])} s`), node('span', '', `候选 ${String(row.candidate_rank).padStart(2, '0')}${row.reviewed ? ' · 已审阅' : ''}`));
    item.append(header, node('p', 'case-item-query', row.query), meta);
    if (state.showGT && row.comparison) {
      const comparison = node('div', 'case-item-comparison');
      comparison.append(comparisonBadge(row.comparison), node('small', '', `IoU ${row.comparison.iou.toFixed(3)}`)); item.append(comparison);
    }
    return item;
  }));
  const active = $('case-list').querySelector('.case-item.active');
  if (active) {
    const list = $('case-list'), bounds = list.getBoundingClientRect(), card = active.getBoundingClientRect();
    if (card.top < bounds.top || card.bottom > bounds.bottom) {
      list.scrollTop += card.top - bounds.top - list.clientHeight / 2 + card.height / 2;
    }
  }
}

function applyFilters() {
  state.filtered = filterCases(state.index.cases, state.query, state.filter, state.arm, state.comparison);
  renderList();
  $('empty-state').hidden = Boolean(state.filtered.length);
  if (!state.filtered.length) {
    state.request++; stopPlayback(); videoComparison.pause(); state.current = null;
    $('case-detail').hidden = true; $('loading').hidden = true; $('load-error').hidden = true;
    return;
  }
  if (!state.filtered.some(c => c.id === state.current?.id)) selectCase(state.filtered[0].id);
  else renderNavigation();
}

async function selectCase(id, updateURL = true) {
  stopPlayback(); videoComparison.pause();
  const ticket = ++state.request;
  $('load-error').hidden = true; $('loading').hidden = false; $('case-detail').hidden = true;
  try {
    const row = cache.get(id) || await requestJSON(`/api/cases/${encodeURIComponent(id)}`);
    cache.set(id, row);
    if (ticket !== state.request) return;
    state.current = row;
    state.frame = Math.max(0, row.frames.findIndex(f => f.region === 'inside'));
    state.region = 'all'; state.highlights.clear(); state.facts.clear(); state.focusLabel = '';
    $('loading').hidden = true; $('empty-state').hidden = true; $('case-detail').hidden = false;
    if (updateURL) {
      const url = new URL(location.href); url.searchParams.set('case', id);
      history.replaceState(null, '', url);
    }
    renderCase(); renderList();
    closeSidebar();
  } catch (error) {
    if (ticket !== state.request) return;
    $('loading').hidden = true;
    $('load-error').replaceChildren(node('span', '', error.message), button('重试读取', 'text-button', () => selectCase(id)));
    $('load-error').hidden = false;
  }
}

function renderNavigation() {
  const index = state.filtered.findIndex(c => c.id === state.current?.id);
  $('case-position').textContent = `${index + 1} / ${state.filtered.length}`;
  $('previous-case').disabled = index <= 0;
  $('next-case').disabled = index < 0 || index >= state.filtered.length - 1;
}
function moveCase(offset) {
  const index = state.filtered.findIndex(c => c.id === state.current?.id);
  if (state.filtered[index + offset]) selectCase(state.filtered[index + offset].id);
}
function renderCase() {
  const row = state.current;
  $('case-id').textContent = `QID ${row.qid} / 候选 ${String(row.candidate_rank).padStart(2, '0')}${row.arm ? ` / ${row.arm === 'QV' ? 'Q+V' : 'Q'}` : ''}`;
  $('case-verdict').replaceChildren(pill(row.evaluation.verdict, verdicts));
  $('query-title').textContent = row.query;
  $('review-mark').hidden = !row.reviewed;
  $('case-metadata').replaceChildren(...[
    ['视频', row.vid], ['候选区间', `[${sec(row.window[0])}, ${sec(row.window[1])}) s`],
    ['视频时长', `${sec(row.duration)} s`],
  ].map(([key, value]) => { const e = node('span', '', `${key}  `); e.append(node('strong', '', value)); return e; }));
  $('pair-switch').hidden = !row.paired_request_id;
  $('pair-switch').replaceChildren(...(row.paired_request_id ? [button(`查看同区间 ${row.arm === 'Q' ? 'Q+V' : 'Q'} →`, 'text-button', () => {
    state.arm = 'all'; state.filter = 'all'; state.comparison = 'all'; renderSummary();
    state.filtered = filterCases(state.index.cases, state.query, state.filter, state.arm, state.comparison);
    selectCase(row.paired_request_id);
  })] : []));
  const steps = [
    ['REZE Direct', `候选 ${row.candidate_rank} · ${sec(row.window[0])}–${sec(row.window[1])} s`],
    ['选取已有帧', `${row.frames.length} 帧 · 前 / 内 / 后`],
    ['Qwen 单次验证', row.arm ? `${row.arm === 'QV' ? 'Q+V 价值证据提示' : 'Q 通用条件核查'} · 不修改区间` : '事实 · 相关性 · 价值 · 边界'],
    ['CPU 契约检查', verdicts[row.evaluation.verdict]?.label || row.evaluation.verdict],
  ];
  $('pipeline').replaceChildren(...steps.map(([label, detail], i) => {
    const item = node('div', 'pipeline-step');
    item.append(node('span', 'step-number', `0${i + 1}`), node('h3', '', label), node('p', '', detail));
    return item;
  }));
  $('frame-count').textContent = `${row.frames.length} 张原输入帧`;
  const waiting = ['reserved', 'not_attempted'].includes(row.record.status);
  const invalid = !row.assessment_is_valid && !waiting;
  $('contract-banner').hidden = !(invalid || waiting || row.record.normalization?.changed);
  if (invalid) {
    const details = node('details'); details.append(node('summary', '', '查看原始错误'), node('code', '', row.record.error || 'Invalid output'));
    $('contract-banner').replaceChildren(node('strong', '', '原响应未通过契约 · 以下保留原始模型字段'), node('span', '', contractExplanation(row.record.error)), details);
  } else if (waiting) {
    $('contract-banner').replaceChildren(node('strong', '', row.record.status === 'reserved' ? '本条正在生成' : '本条尚未运行'), node('span', '', '输入帧与任务条件已经冻结；响应写入后自动更新。当前没有可展示的模型输出。'));
  } else if (row.record.normalization?.changed) {
    $('contract-banner').replaceChildren(node('strong', '', '已做引用去重'), node('span', '', '下方显示已保存的去重字段，原始响应与去重明细保留在“原始记录”。'));
  }
  $('show-gt').disabled = row.evaluation_available === false;
  $('show-gt').title = row.evaluation_available === false ? '推理退出并完成CPU评价后可查看；页面不读取GT文件。' : '';
  if (row.evaluation_available === false) { state.showGT = false; $('show-gt').checked = false; }
  renderNavigation(); renderFrame(); renderTabs(); renderEvaluation(); renderCaseComparison();
  videoComparison.render(row, state.showVideos);
}

function visibleFrames() {
  return state.current.frames.filter(f => state.region === 'all' || f.region === state.region);
}
function selectFrame(id, scroll = true) {
  const index = state.current.frames.findIndex(f => f.id === id);
  if (index < 0) { toast(`${id} 不在这次输入的帧中，不能显示为已见证据。`); return; }
  if (state.region !== 'all' && state.current.frames[index].region !== state.region) state.region = 'all';
  state.frame = index; renderFrame();
  if (scroll) {
    const active = $('filmstrip').querySelector('.thumbnail.active');
    if (active) $('filmstrip').scrollLeft = Math.max(0, active.offsetLeft - $('filmstrip').offsetLeft - $('filmstrip').clientWidth / 2 + active.clientWidth / 2);
  }
}
function moveFrame(offset) {
  const frames = visibleFrames();
  const currentID = state.current.frames[state.frame].id;
  const index = frames.findIndex(f => f.id === currentID);
  const next = frames[index + offset];
  if (next) selectFrame(next.id);
  else stopPlayback();
}
function stopPlayback() {
  if (state.playing) clearInterval(state.playing);
  state.playing = null;
  $('play-frames').replaceChildren(document.createTextNode('▶ '), node('span', '', '播放采样帧'));
  $('play-frames').setAttribute('aria-label', '播放采样帧');
}
function togglePlayback() {
  if (state.playing) { stopPlayback(); return; }
  const frames = visibleFrames();
  if (frames.at(-1)?.id === state.current.frames[state.frame].id) selectFrame(frames[0].id);
  $('play-frames').replaceChildren(document.createTextNode('Ⅱ '), node('span', '', '暂停回放'));
  $('play-frames').setAttribute('aria-label', '暂停回放');
  state.playing = setInterval(() => moveFrame(1), 1000);
}
function renderFrame() {
  const frame = state.current.frames[state.frame];
  $('image-error').hidden = true;
  const image = $('main-frame');
  image.alt = `QID ${state.current.qid}，${frame.id}，${frame.pts.toFixed(3)} 秒，${regions[frame.region]}`;
  if (image.getAttribute('src') !== frame.url) image.src = frame.url;
  image.onerror = () => { $('image-error').hidden = false; };
  image.onload = () => { $('image-error').hidden = true; };
  $('frame-region').replaceChildren(node('span', `pill ${frame.region === 'inside' ? 'teal' : 'slate'}`, regions[frame.region]));
  $('frame-id').textContent = frame.id;
  $('frame-position').textContent = `${frame.pts.toFixed(3)} s  ·  ${state.frame + 1} / ${state.current.frames.length}`;
  $('source-caption').textContent = `源帧 #${frame.source_frame_id}  ·  ${frame.shape[1]} × ${frame.shape[0]} px  ·  PTS ${frame.pts.toFixed(6)} s`;
  $('evidence-focus').hidden = !state.focusLabel;
  $('evidence-focus-text').textContent = `${state.focusLabel} · ${state.highlights.size} 张关联帧`;
  const frames = visibleFrames();
  const localIndex = frames.findIndex(f => f.id === frame.id);
  $('previous-frame').disabled = localIndex <= 0;
  $('next-frame').disabled = localIndex >= frames.length - 1;
  $('region-filters').replaceChildren(...[['all', '全部'], ...Object.entries(regions)].map(([key, label]) => {
    const count = key === 'all' ? state.current.frames.length : state.current.frames.filter(f => f.region === key).length;
    const b = button(`${label} ${count}`, `region-filter ${state.region === key ? 'active' : ''}`, () => {
      stopPlayback(); state.region = key;
      const subset = visibleFrames();
      if (subset.length && !subset.some(f => f.id === frame.id)) state.frame = state.current.frames.findIndex(f => f.id === subset[0].id);
      renderFrame();
    });
    b.disabled = count === 0; b.setAttribute('aria-pressed', String(state.region === key));
    return b;
  }));
  const scroll = $('filmstrip').scrollLeft;
  $('filmstrip').replaceChildren(...frames.map(f => {
    const b = button('', `thumbnail ${f.id === frame.id ? 'active' : ''} ${state.highlights.has(f.id) ? 'linked' : ''}`, () => { stopPlayback(); selectFrame(f.id, false); });
    b.dataset.frameId = f.id; b.title = `${f.id} · ${f.pts.toFixed(3)}s · ${regions[f.region]}`;
    b.setAttribute('aria-label', b.title); b.setAttribute('aria-pressed', String(f.id === frame.id));
    const img = node('img'); img.src = f.url; img.alt = ''; img.loading = 'lazy'; img.decoding = 'async';
    b.append(img, node('small', '', `${sec(f.pts)}s`)); return b;
  }));
  $('filmstrip').scrollLeft = scroll;
  renderTimeline();
}

function renderTimeline() {
  const row = state.current;
  const [start, end] = timelineDomain(row, state.fullTimeline);
  const width = Math.max(.001, end - start);
  const percent = value => (value - start) / width * 100;
  const track = node('div', 'timeline-track');
  const bar = node('div', 'timeline-bar');
  bar.style.left = `${Math.max(0, percent(row.window[0]))}%`;
  bar.style.width = `${Math.min(100, percent(row.window[1])) - Math.max(0, percent(row.window[0]))}%`;
  bar.title = `Direct 候选 [${sec(row.window[0])}, ${sec(row.window[1])}) 秒`;
  track.append(bar);
  row.frames.forEach((f, index) => {
    const mark = button('', `timeline-marker ${state.frame === index ? 'current' : ''} ${state.highlights.has(f.id) ? 'highlight' : ''}`, () => { stopPlayback(); selectFrame(f.id); });
    mark.style.left = `${percent(f.pts)}%`; mark.title = `${f.id} · ${f.pts.toFixed(3)}s · ${regions[f.region]}`;
    mark.setAttribute('aria-label', mark.title); track.append(mark);
  });
  const ticks = node('div', 'timeline-ticks');
  for (let i = 0; i <= 4; i++) ticks.append(node('span', '', sec(start + width * i / 4, 1)));
  const children = [track];
  if (state.showGT) {
    const gt = node('div', 'timeline-track gt-track');
    (row.evaluation.gt_windows || []).forEach(([a, b]) => {
      if (b <= start || a >= end) return;
      const segment = node('div', 'timeline-bar');
      segment.style.left = `${Math.max(0, percent(a))}%`;
      segment.style.width = `${Math.min(100, percent(b)) - Math.max(0, percent(a))}%`;
      segment.title = `GT [${a}, ${b}] 秒 · 仅用于离线评价`; gt.append(segment);
    });
    children.push(gt);
  }
  children.push(ticks); $('timeline').replaceChildren(...children);
  $('timeline-scale').textContent = state.fullTimeline ? '切换局部' : '切换全片';
  $('gt-legend').hidden = !state.showGT;
}

function focusFacts(ids) {
  stopPlayback();
  const missing = ids.filter(id => !(state.current.assessment?.facts || []).some(f => f.id === id));
  if (missing.length) toast(`原输出引用了 ${missing.join('、')}，但 facts 中没有对应条目。保留原失败，不补造事实。`);
  const frameIDs = evidenceFrames(state.current.assessment, ids);
  state.facts = new Set(ids); state.highlights = new Set(frameIDs);
  state.focusLabel = `事实 ${ids.join(' + ')}`;
  if (frameIDs.length) selectFrame(frameIDs[0]); else renderFrame();
  if (state.tab === 'facts') renderTabContent();
}
function focusFrame(id, reasonOnly = false) {
  stopPlayback();
  if (!state.current.frames.some(f => f.id === id)) { toast(`${id} 不在本次输入中，不能作为已见画面展示。`); return; }
  state.highlights = new Set([id]); state.facts.clear();
  state.focusLabel = reasonOnly ? `仅在理由中提及 ${id}` : `帧引用 ${id}`;
  selectFrame(id); if (state.tab === 'facts') renderTabContent();
}
function renderTabs() {
  $('tabs').replaceChildren(...tabs.map(([key, label]) => {
    const actualLabel = key === 'judgments' && state.current.arm ? 'Query 条件' : label;
    const b = button(actualLabel, `tab ${state.tab === key ? 'active' : ''}`, () => {
      state.tab = key; renderTabs(); $(`tab-${key}`).focus({ preventScroll: true });
    });
    b.id = `tab-${key}`; b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', String(state.tab === key));
    b.setAttribute('aria-controls', 'tab-content'); b.tabIndex = state.tab === key ? 0 : -1;
    if (key === 'facts') b.append(node('span', '', String(state.current.assessment?.facts?.length || 0)));
    if (key === 'values') b.append(node('span', '', '5'));
    return b;
  }));
  $('tab-content').setAttribute('aria-labelledby', `tab-${state.tab}`);
  renderTabContent();
}

function emptyPanel(title, text) {
  const empty = node('div', 'empty-reasoning');
  empty.append(node('span', '', '◫'), node('h4', '', title), node('p', '', text)); return empty;
}
function frameReference(id, reasonOnly = false) {
  const f = state.current.frames.find(frame => frame.id === id);
  const b = button(id, `frame-ref ${reasonOnly ? 'text-only' : ''}`, () => focusFrame(id, reasonOnly));
  b.title = f ? `${f.pts.toFixed(3)}s · ${regions[f.region]}${reasonOnly ? ' · 仅理由提及' : ''}` : '不在本次输入帧中';
  return b;
}
function assessmentReferences(value, field) {
  const box = node('div');
  const refs = node('div', 'reference-row'); refs.append(node('span', 'reference-label', '事实引用'));
  if (!value.evidence?.length) refs.append(node('span', 'small-muted', '无'));
  else value.evidence.forEach(id => {
    const exists = (state.current.assessment?.facts || []).some(f => f.id === id);
    refs.append(button(id, `fact-ref ${exists ? '' : 'broken'}`, () => focusFacts([id])));
  });
  box.append(refs);
  const audit = state.current.diagnostics?.links?.find(link => link.field === field);
  if (audit?.reason_frame_ids_not_in_structured_evidence?.length) {
    const notes = node('details', 'unbound-references');
    notes.append(node('summary', '', `理由另提到 ${audit.reason_frame_ids_not_in_structured_evidence.length} 帧，未绑定到此处事实引用`));
    const links = node('div', 'reference-row');
    audit.reason_frame_ids_not_in_structured_evidence.forEach(id => links.append(frameReference(id, true)));
    notes.append(links); box.append(notes);
  }
  return box;
}
function assessmentCard(title, subtitle, value, field) {
  const card = node('article', 'assessment-card');
  const head = node('div', 'assessment-heading'), name = node('h4', '', title);
  name.append(node('small', '', subtitle)); head.append(name, pill(value?.state)); card.append(head);
  if (!value) { card.append(node('p', 'small-muted', '原响应没有保存此字段。')); return card; }
  if (value.quote) card.append(node('blockquote', 'quote', value.quote));
  card.append(node('p', 'assessment-reason', value.reason || '原响应未给出理由。'), assessmentReferences(value, field));
  if (value.same_event) card.append(node('p', 'assessment-note', `同一次事件：${states[value.same_event]?.label || value.same_event}`));
  return card;
}
function requirementCard(requirement) {
  const row = state.current;
  const check = row.assessment?.checks?.find(c => c.requirement_id === requirement.id);
  const card = assessmentCard(`${requirement.id} · ${requirement.question}`, requirement.dimensions.join(' / '), check, requirement.id);
  card.dataset.requirementId = requirement.id;
  if (!check) card.append(node('p', 'assessment-note', '此处是预先冻结的核查问题，尚无对应模型判断。'));
  if (requirement.query_quotes?.length) {
    const source = node('div', 'query-source');
    source.append(
      node('p', 'query-source-label', '对应 Query 原文'),
      node('blockquote', 'quote', requirement.query_quotes.join(' / ')),
    );
    card.append(source);
  }
  if (requirement.depends_on?.length) card.append(node('p', 'assessment-note', `前置条件：${requirement.depends_on.join('、')}`));
  if (check?.unknown_reason) {
    const explanations = { dependency_unresolved: '前置条件尚未确认', not_visible_in_samples: '采样帧中没有足够可见证据' };
    card.append(node('p', 'assessment-note', `不足原因：${explanations[check.unknown_reason] || check.unknown_reason}`));
  }
  if (check?.scope_status) card.append(node('p', 'assessment-note', `事件归属：${check.scope_status}`));
  return card;
}
function renderRequirements(target) {
  target.append(node('p', 'tab-intro', '逐项核对原query的条件。条件来自冻结任务契约；状态、理由与事实引用来自本条模型响应。当前方案不判断或改写区间边界。'));
  (state.current.contract?.requirements || []).forEach(r => target.append(requirementCard(r)));
}
function renderConditionValues(target) {
  target.append(node('p', 'tab-intro', '价值维度由任务契约映射到核查条件；以下是这些条件的证据，不是独立的高光分数。Q+V 在提示中增加相应的价值证据引导。'));
  valueDimensions.forEach(([key, title, description], index) => {
    const requirements = (state.current.contract?.requirements || []).filter(r => r.dimensions.includes(key));
    const card = node('article', 'value-card'), header = node('div', 'assessment-heading');
    const name = node('h4', '', `${String(index + 1).padStart(2, '0')} · ${title}`);
    name.append(node('small', '', key));
    header.append(name, node('span', 'pill slate', requirements.length ? `${requirements.length} 个关联条件` : '不适用 · 任务契约'));
    card.append(header, node('p', 'value-definition', description));
    if (!requirements.length) card.append(node('p', 'small-muted', '本query未要求这个维度；这不是模型判定该视频没有此类价值。'));
    else requirements.forEach(r => card.append(requirementCard(r)));
    target.append(card);
  });
}
function renderTabContent() {
  const row = state.current, assessment = row.assessment;
  const target = $('tab-content'); target.replaceChildren();
  if (row.arm && state.tab === 'judgments') { renderRequirements(target); return; }
  if (row.arm && state.tab === 'values') { renderConditionValues(target); return; }
  if (!assessment && state.tab !== 'raw') {
    const waiting = ['reserved', 'not_attempted'].includes(row.record.status);
    target.append(emptyPanel(waiting ? '等待本条模型响应' : '没有可展示的结构化字段', waiting ? '可以先查看输入帧和Query条件。模型响应写入后自动更新；页面不触发生成。' : '原始响应未解析为对象，可在“原始记录”中查看原文。')); return;
  }
  if (state.tab === 'facts') {
    const facts = assessment.facts || [];
    target.append(node('p', 'tab-intro', '模型依据当前 query 描述可见事实。点击 e1 或帧 ID，查看它实际引用的画面。'));
    if (!facts.length) target.append(emptyPanel('原响应没有生成事实', 'facts = []。即使模型给出了判断或理由，也不能将它们补写成有来源的事实。'));
    facts.forEach((fact, index) => {
      const card = node('article', `fact-card ${state.facts.has(fact.id) ? 'selected' : ''}`);
      card.dataset.factId = fact.id;
      const header = node('div', 'fact-heading'), label = node('div');
      const membership = [...new Set((fact.frames || []).map(id => row.frames.find(f => f.id === id)?.region || '未提供'))];
      label.append(button(fact.id, 'fact-anchor', () => focusFacts([fact.id])), node('span', 'fact-region', membership.map(r => regions[r] || r).join(' + ')));
      header.append(label, node('span', 'fact-number', `${String(index + 1).padStart(2, '0')} / ${String(facts.length).padStart(2, '0')}`));
      const refs = node('div', 'reference-row'); refs.append(node('span', 'reference-label', '来源帧'));
      (fact.frames || []).forEach(id => refs.append(frameReference(id)));
      card.append(header, node('p', 'fact-text', fact.text), refs); target.append(card);
    });
  } else if (state.tab === 'judgments') {
    target.append(node('p', 'tab-intro', 'Query 判断与两端边界分别保存；以下是模型原话，不代表独立确认的事实。'));
    target.append(assessmentCard('Query 相关性', 'query_match', assessment.query_match, 'query'));
    target.append(assessmentCard('起点判断', 'boundary.start', assessment.boundary?.start, 'boundary.start'));
    target.append(assessmentCard('终点判断', 'boundary.end', assessment.boundary?.end, 'boundary.end'));
    const missing = node('div', 'missing-block'); missing.append(node('h4', '', '仍缺少的证据'));
    if (assessment.missing_evidence?.length) {
      const list = node('ul'); assessment.missing_evidence.forEach(text => list.append(node('li', '', text))); missing.append(list);
    } else missing.append(node('p', 'small-muted', '原响应没有列出缺失证据。'));
    missing.append(node('p', 'assessment-note', '只记录问题；本轮没有自动回看或补充推理。')); target.append(missing);
  } else if (state.tab === 'values') {
    target.append(node('p', 'tab-intro', '五类价值与当前 query 的关系。NA 表示模型判为不适用，不等于低价值；价值字段不直接触发拒绝。'));
    valueDimensions.forEach(([key, title, description], index) => {
      const value = assessment.values?.[key];
      const card = node('article', 'value-card'), header = node('div', 'assessment-heading');
      const name = node('div', 'value-title'); name.append(node('span', 'value-index', `0${index + 1}`));
      const text = node('h4', '', title); text.append(node('small', '', key)); name.append(text);
      header.append(name, pill(value?.state)); card.append(header, node('p', 'value-definition', description));
      if (value) card.append(node('p', 'assessment-reason', value.reason || '未保存理由'), assessmentReferences(value, `value.${key}`));
      else card.append(node('p', 'small-muted', '原响应没有此字段。'));
      target.append(card);
    });
  } else renderRaw(target);
}

function renderRaw(target) {
  const row = state.current;
  const nav = node('div', 'raw-tabs');
  [['response', '模型原文'], ['prompt', '实际提示'], ...(row.arm ? [['contract', '任务条件'], ['normalization', '去重明细']] : []), ['base', 'Direct 输出'], ['source', '来源 / 耗时']].forEach(([key, label]) => {
    const b = button(label, `raw-tab ${state.rawTab === key ? 'active' : ''}`, () => { state.rawTab = key; renderTabContent(); });
    b.setAttribute('aria-pressed', String(state.rawTab === key)); nav.append(b);
  }); target.append(nav);
  if (state.rawTab === 'response') {
    target.append(node('p', 'tab-intro', '原始 raw_text，保留字段、截断句子和失败内容。不是模型内部思维日志。'), node('pre', '', row.record.raw_text || '未保存原始响应'));
  } else if (state.rawTab === 'prompt') {
    target.append(node('p', 'tab-intro', '实际序列化提示，包含逐帧时间与图像占位符；对应像素见左侧。'), node('pre', '', row.rendered_prompt || '未保存实际提示'));
  } else if (state.rawTab === 'contract') {
    target.append(node('p', 'tab-intro', '根据原query冻结的条件与依赖关系，不是本次模型新生成的判断。'), node('pre', '', JSON.stringify(row.contract, null, 2)));
  } else if (state.rawTab === 'normalization') {
    target.append(node('p', 'tab-intro', '已保存的稳定引用去重记录；不在页面中修写模型响应。'), node('pre', '', JSON.stringify(row.record.normalization || null, null, 2)));
  } else if (state.rawTab === 'base') {
    target.append(node('p', 'tab-intro', 'REZE Direct 原始区间输出。当前候选来自其中一项；verifier 不改写窗口。'));
    if (row.base_record) target.append(node('pre', '', row.base_record.raw_text), node('pre', '', JSON.stringify(row.base_record.parsed, null, 2)));
    else target.append(emptyPanel('未找到对应 Base 记录', '当前候选和 verifier 记录仍可查看。'));
  } else {
    const grid = node('dl', 'provenance-grid');
    const record = row.record;
    const pairs = [
      ['模型', state.index.model], ['记录状态 / finish_reason', `${record.status} / ${record.finish_reason || '—'}`],
      ['本条输入 / 输出 token', `${record.prompt_tokens ?? '—'} / ${record.output_tokens ?? '—'}`],
      ['本条生成耗时（不含 worker 加载/退出）', record.inference_seconds == null ? '—' : `${Number(record.inference_seconds).toFixed(3)} 秒`],
      ['开始时间 · 北京时间', localTime(record.started_at)], ['完成时间 · 北京时间', localTime(record.finished_at)],
      ['原记录', row.provenance.record_path], ['冻结输入', row.provenance.input_path],
      ['旧帧缓存', row.provenance.frame_cache], ['请求 SHA256', row.provenance.request_sha256],
      ['原 ledger SHA256', row.provenance.hashes['ledger.json']], ['原 evaluation SHA256', row.provenance.hashes['evaluation.json']],
    ];
    pairs.forEach(([label, value]) => { const entry = node('div'); entry.append(node('dt', '', label), node('dd', '', String(value ?? '—'))); grid.append(entry); });
    target.append(grid);
  }
}
function localTime(value) {
  if (!value) return '—';
  return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(value));
}
function renderEvaluation() {
  $('evaluation-strip').hidden = !state.showGT;
  if (!state.showGT) return;
  const evaluation = state.current.evaluation;
  const values = [
    ['最大 GT IoU', Number(evaluation.best_gt_iou).toFixed(4)],
    ['IoU < 0.5 代理', evaluation.gt_proxy_error ? '指标错误候选' : '指标非错误候选'],
    ['固定时长规则', evaluation.heuristic_flag ? '报警' : '未报警'],
  ];
  $('evaluation-strip').replaceChildren(node('span', 'evaluation-label', '离线评价对照'), ...values.map(([label, value]) => {
    const e = node('span', '', `${label}  `); e.append(node('strong', '', value)); return e;
  }), node('span', '', 'GT 未进入推理输入；IoU 代理不等于人工语义裁决。'));
}
function closeSidebar() {
  $('sidebar').classList.remove('open'); $('sidebar-scrim').hidden = true;
  $('menu-button').setAttribute('aria-expanded', 'false');
}
function resetFilters() {
  state.filter = 'all'; state.arm = 'all'; state.comparison = 'all'; state.query = ''; $('search').value = ''; renderSummary(); applyFilters();
}

function setGTComparison(enabled) {
  state.showGT = Boolean(enabled && state.index.direct_comparison);
  $('show-gt').checked = state.showGT;
  if (state.showGT) state.fullTimeline = true;
  else state.comparison = 'all';
  renderSummary(); applyFilters();
  if (state.current) { renderTimeline(); renderEvaluation(); renderCaseComparison(); }
}
$('show-comparison').addEventListener('change', event => setGTComparison(event.target.checked));
function openDirectComparison() {
  setGTComparison(true);
  $('direct-comparison').scrollIntoView({ block: 'start' });
}
$('open-comparison').addEventListener('click', openDirectComparison);
function openVideoComparison() {
  if (!state.current) { toast('请先选择一条候选。'); return; }
  state.showVideos = true; videoComparison.render(state.current, true);
  $('video-comparison').scrollIntoView({ block: 'start' });
}
$('open-videos').addEventListener('click', openVideoComparison);
$('comparison-filter').addEventListener('change', event => { state.comparison = event.target.value; applyFilters(); });

$('search').addEventListener('input', event => { state.query = event.target.value; applyFilters(); });
$('clear-filters').addEventListener('click', resetFilters);
$('previous-case').addEventListener('click', () => moveCase(-1));
$('next-case').addEventListener('click', () => moveCase(1));
$('previous-frame').addEventListener('click', () => { stopPlayback(); moveFrame(-1); });
$('next-frame').addEventListener('click', () => { stopPlayback(); moveFrame(1); });
$('play-frames').addEventListener('click', togglePlayback);
$('clear-evidence').addEventListener('click', () => {
  state.facts.clear(); state.highlights.clear(); state.focusLabel = ''; renderFrame(); renderTabContent();
});
$('timeline-scale').addEventListener('click', () => { state.fullTimeline = !state.fullTimeline; renderTimeline(); });
$('show-gt').addEventListener('change', event => setGTComparison(event.target.checked));
$('zoom-frame').addEventListener('click', () => {
  stopPlayback(); const frame = state.current.frames[state.frame];
  $('dialog-image').src = frame.url; $('dialog-image').alt = $('main-frame').alt;
  $('dialog-label').textContent = `${frame.id} · ${frame.pts.toFixed(6)} s · ${regions[frame.region]} · 源帧 #${frame.source_frame_id}`;
  $('image-dialog').showModal();
});
$('close-dialog').addEventListener('click', () => $('image-dialog').close());
$('image-dialog').addEventListener('click', event => { if (event.target === $('image-dialog')) $('image-dialog').close(); });
$('menu-button').addEventListener('click', () => {
  const open = $('sidebar').classList.toggle('open'); $('sidebar-scrim').hidden = !open;
  $('menu-button').setAttribute('aria-expanded', String(open));
});
$('sidebar-scrim').addEventListener('click', closeSidebar);
$('download-record').addEventListener('click', () => {
  const blob = new Blob([JSON.stringify(state.current, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob), link = node('a'); link.href = url;
  link.download = `${state.current.id}_trace.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 2000);
});
$('tabs').addEventListener('keydown', event => {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault(); event.stopPropagation();
  let index = tabs.findIndex(([key]) => key === state.tab);
  if (event.key === 'Home') index = 0;
  else if (event.key === 'End') index = tabs.length - 1;
  else index = (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
  state.tab = tabs[index][0]; renderTabs(); $(`tab-${state.tab}`).focus();
});
document.addEventListener('keydown', event => {
  if (!state.current || /INPUT|TEXTAREA|SELECT|BUTTON/.test(event.target.tagName) || $('image-dialog').open) return;
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    event.preventDefault(); stopPlayback(); moveFrame(event.key === 'ArrowLeft' ? -1 : 1);
  }
  if (event.key === 'Escape') closeSidebar();
});
document.addEventListener('visibilitychange', () => { if (document.hidden) { stopPlayback(); videoComparison.pause(); } });
async function refreshData(manual = false) {
  if (state.refreshing || !state.index) return;
  state.refreshing = true;
  $('refresh-data').disabled = true;
  try {
    const index = await requestJSON('/api/cases');
    const before = new Map(state.index.cases.map(c => [c.id, c.record_version]));
    const changed = new Set(index.cases.filter(c => c.record_version !== before.get(c.id)).map(c => c.id));
    changed.forEach(id => cache.delete(id));
    const evaluationChanged = index.evaluation_ready !== state.index.evaluation_ready;
    if (evaluationChanged) cache.clear();
    state.index = index; renderSummary();
    state.filtered = filterCases(index.cases, state.query, state.filter, state.arm, state.comparison);
    const currentID = state.current?.id, ticket = state.request;
    if (currentID && state.filtered.some(c => c.id === currentID)) {
      if (changed.has(currentID) || evaluationChanged) {
        const row = await requestJSON(`/api/cases/${encodeURIComponent(currentID)}`);
        if (ticket === state.request && state.current?.id === currentID) {
          cache.set(currentID, row); state.current = row; renderCase();
        }
      }
      renderList(); renderNavigation();
    } else applyFilters();
    $('refresh-status').textContent = `更新于 ${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`;
    if (manual) toast('已读取最新记录');
  } catch (error) {
    $('refresh-status').textContent = '读取失败，请刷新';
    if (manual) toast(error.message);
  } finally {
    state.refreshing = false; $('refresh-data').disabled = false;
  }
}
$('refresh-data').addEventListener('click', () => refreshData(true));
async function initialize() {
  try {
    state.index = await requestJSON('/api/cases');
    state.filtered = state.index.cases;
    renderSummary(); renderList();
    const requested = new URL(location.href).searchParams.get('case');
    const initial = state.filtered.find(row => row.id === requested) || state.filtered[0];
    if (initial) await selectCase(initial.id, true);
    else { $('loading').hidden = true; $('empty-state').hidden = false; }
    if (new URL(location.href).searchParams.get('view') === 'compare') openDirectComparison();
    if (new URL(location.href).searchParams.get('view') === 'video') openVideoComparison();
  } catch (error) {
    $('loading').hidden = true;
    $('load-error').replaceChildren(node('span', '', `无法加载实验记录：${error.message}`), button('重新加载', 'text-button', () => location.reload()));
    $('load-error').hidden = false;
  }
}
initialize();
setInterval(() => { if (state.index?.live && !document.hidden) refreshData(); }, 15000);
