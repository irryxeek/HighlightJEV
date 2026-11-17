import assert from 'node:assert/strict';
import test from 'node:test';
import { filterCases, evidenceFrames, formatSeconds, timelineDomain, contractExplanation } from '../web/model.mjs';

const rows = [
  { id: 'qv_2_w01', qid: 2, vid: 'Example', query: 'A man holds a snake.', verdict: 'invalid' },
  { id: 'qv_1_w01', qid: 1, vid: 'Second', query: 'A woman looks at a phone.', verdict: 'flagged' },
];
test('paired arm filtering preserves Q/QV identity and pending states', () => {
  const paired = [{ ...rows[0], id: 'a__Q', arm: 'Q', verdict: 'supported' }, { ...rows[0], id: 'a__QV', arm: 'QV', verdict: 'pending' }];
  assert.deepEqual(filterCases(paired, '', 'all', 'QV'), [paired[1]]);
  assert.deepEqual(filterCases(paired, '', 'pending', 'Q'), []);
  assert.deepEqual(filterCases(paired, '', 'pending'), [paired[1]]);
});
test('filter preserves frozen order and searches case-insensitively without changing states', () => {
  assert.deepEqual(filterCases(rows), rows);
  assert.deepEqual(filterCases(rows, '  SNAKE  ', 'invalid'), [rows[0]]);
  assert.deepEqual(filterCases(rows, 'qv_1'), [rows[1]]);
  assert.deepEqual(filterCases(rows, 'phone', 'invalid'), []);
  assert.deepEqual(filterCases(rows, 'Example'), [rows[0]]);
});
test('reference navigation never invents evidence for missing facts', () => {
  const value = { facts: [{ id: 'e1', frames: ['f0001', 'f0002'] }, { id: 'e2', frames: ['f0002'] }] };
  assert.deepEqual(evidenceFrames(value, ['e1', 'e2', 'e9']), ['f0001', 'f0002']);
  assert.deepEqual(evidenceFrames(value, ['e9']), []);
  assert.deepEqual(evidenceFrames(null, ['e1']), []);
  assert.deepEqual(value.facts[0].frames, ['f0001', 'f0002']);
});
test('time formatting preserves integer trailing zeroes', () => {
  assert.equal(formatSeconds(150, 0), '150');
  assert.equal(formatSeconds(10), '10');
  assert.equal(formatSeconds(0), '0');
  assert.equal(formatSeconds(28.2282, 3), '28.228');
  assert.equal(formatSeconds('invalid'), '—');
});
test('local timeline includes candidate and context; full timeline is the whole clip', () => {
  const row = { window: [28, 37], duration: 150, frames: [{ pts: 24.725 }, { pts: 40.741 }] };
  assert.deepEqual(timelineDomain(row), [23.725, 41.741]);
  assert.deepEqual(timelineDomain(row, true), [0, 150]);
  assert.deepEqual(timelineDomain({ window: [0, 150], duration: 150, frames: [{ pts: 1 }] }), [0, 150]);
});
test('empty query evidence is not described exclusively as outside evidence', () => {
  assert.match(contractExplanation('ValueError: Query direct evidence must be entirely inside candidate'), /也可能是引用列表为空/);
  assert.match(contractExplanation('ValueError: Missing or duplicate fact reference'), /不存在/);
});
test('Direct comparison filters retain missed invalid and uncertain cases without calling them detected', () => {
  const paired = [
    { ...rows[0], arm: 'Q', verdict: 'invalid', comparison: { base_class: 'negative', outcome: 'missed' } },
    { ...rows[1], arm: 'Q', verdict: 'flagged', comparison: { base_class: 'negative', outcome: 'caught' } },
    { ...rows[0], arm: 'QV', verdict: 'supported', comparison: { base_class: 'negative', outcome: 'missed' } },
    { ...rows[1], arm: 'QV', verdict: 'flagged', comparison: { base_class: 'positive', outcome: 'false_alarm' } },
  ];
  assert.deepEqual(filterCases(paired, '', 'all', 'all', 'negative'), paired.slice(0, 3));
  assert.deepEqual(filterCases(paired, '', 'all', 'Q', 'missed'), [paired[0]]);
  assert.deepEqual(filterCases(paired, '', 'all', 'all', 'caught'), [paired[1]]);
  assert.deepEqual(filterCases(paired, '', 'all', 'all', 'miss_supported'), [paired[2]]);
  assert.deepEqual(filterCases(paired, '', 'all', 'all', 'false_alarm'), [paired[3]]);
  assert.deepEqual(filterCases(rows, '', 'all', 'all', 'negative'), []);
});
