export const verdicts = {
  flagged: { label: '需核查', tone: 'amber' },
  supported: { label: '支持', tone: 'teal' },
  insufficient: { label: '证据不足', tone: 'slate' },
  invalid: { label: '引用无效', tone: 'red' },
  running: { label: '正在生成', tone: 'amber' },
  pending: { label: '尚未运行', tone: 'slate' },
  runtime_error: { label: '运行失败', tone: 'red' },
  interrupted: { label: '已中断', tone: 'red' },
};
export const states = {
  supported: { label: '有证据支持', tone: 'teal' },
  contradicted: { label: '有反证', tone: 'red' },
  unknown: { label: '尚不确定', tone: 'amber' },
  not_applicable: { label: '不适用', tone: 'slate' },
  too_early: { label: '过早', tone: 'amber' },
  too_late: { label: '过晚', tone: 'amber' },
};
export const regions = { before: '片前', inside: '片内', after: '片后' };
export const valueDimensions = [
  ['outcome', '结果', '完成与状态变化'],
  ['information', '信息', '理解事件所需的可见细节'],
  ['emotion', '情感', '可见反应及事件归属'],
  ['action', '动作', '相关动作阶段与质量'],
  ['sensory', '感官', '可见外观与画面构图'],
];
export const comparisonFilters = [
  ['all', '全部对照结果'], ['negative', 'Direct 原负样本 · IoU < 0.5'],
  ['caught', '原负样本 · 已检出'], ['missed', '原负样本 · 未检出'],
  ['miss_supported', '原负样本 · 仍判支持'], ['false_alarm', '原正样本 · 被误报'],
  ['positive', 'Direct 原正样本 · IoU ≥ 0.5'],
];
export function matchesComparison(row, filter) {
  if (filter === 'all') return true;
  const c = row.comparison;
  if (!c) return false;
  if (filter === 'negative' || filter === 'positive') return c.base_class === filter;
  if (filter === 'miss_supported') return c.base_class === 'negative' && row.verdict === 'supported';
  return c.outcome === filter;
}
export function filterCases(cases, query = '', verdict = 'all', arm = 'all', comparison = 'all') {
  const search = query.trim().toLowerCase();
  return cases.filter(row => (arm === 'all' || row.arm === arm) && (verdict === 'all' || row.verdict === verdict)
    && matchesComparison(row, comparison)
    && (!search || `${row.qid} ${row.id} ${row.query} ${row.vid}`.toLowerCase().includes(search)));
}
export function evidenceFrames(assessment, ids) {
  const facts = assessment?.facts || [];
  return [...new Set(ids.flatMap(id => facts.filter(f => f.id === id).flatMap(f => f.frames || [])))];
}
export function formatSeconds(number, digits = 2) {
  return Number.isFinite(Number(number)) ? String(Number(Number(number).toFixed(digits))) : '—';
}
export function timelineDomain(row, full = false) {
  if (full) return [0, row.duration];
  const times = row.frames.map(f => f.pts);
  return [Math.max(0, Math.min(row.window[0], ...times) - 1), Math.min(row.duration, Math.max(row.window[1], ...times) + 1)];
}
export function contractExplanation(error = '') {
  const messages = [
    ['Query direct evidence', 'Query 的明确判断没有全部引用片内事实；也可能是引用列表为空。'],
    ['Missing or duplicate fact', '判断引用了不存在的事实 ID，或重复引用了同一事实。'],
    ['literal request', 'Query 引文不是原请求的精确子串。'],
    ['mix inside and context', '同一条事实混合引用了片内与片外帧。'],
    ['requires after', '截断判断缺少片后继续证据。'],
    ['requires before', '截断判断缺少片前继续证据。'],
    ['requires inside', '该判断缺少片内直接证据。'],
    ['Value judgment needs evidence', '价值判断给出明确结论，但没有引用事实。'],
  ];
  return messages.find(([needle]) => error.includes(needle))?.[1] || '原响应未通过冻结输出契约；保留原始失败状态。';
}
