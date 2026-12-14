import {test} from 'node:test';
import assert from 'node:assert/strict';
import {localDeadlineToIso, selectNextAction} from '../app/js/next-action.mjs';

const now = Date.parse('2026-12-13T06:00:00.000Z');
const before = '2026-12-12T06:00:00.000Z';
const soon = '2026-12-14T06:00:00.000Z';
const later = '2026-12-15T06:00:00.000Z';
const job = (id, dueAt, fields = {}) => ({id, title: '업무 ' + id, state: 'pending_approval', payload: {dueAt}, ...fields});

test('UX-06-2: ambiguous IDs cannot point to a completed or different task', () => {
  const pending = job(1, before);
  const fallback = job(2, soon);
  assert.equal(selectNextAction([pending, fallback], now, row => row.id === 2).id, 2);
  assert.equal(selectNextAction([pending, job(1, later, {state: 'done'})], now,
    row => row.state === 'pending_approval'), null);
  for (const other of [job(1, later, {state: 'done'}), job(1, soon, {title: 'different'})]) {
    for (const pair of [[pending, other], [other, pending]]) {
      assert.equal(selectNextAction(pair, now), null);
      assert.equal(selectNextAction([...pair, fallback], now).id, 2);
    }
  }
});

test('recommends soonest confirmed deadline without reordering the task list', () => {
  const input = Object.freeze([job(1, undefined), job(2, later), job(3, soon)]);
  assert.deepEqual(selectNextAction(input, now), {id: 3, title: '업무 3', due: Date.parse(soon), reason: 'earliest_deadline'});
  assert.deepEqual(input.map(row => row.id), [1, 2, 3]);
});
test('flags overdue and exact boundary', () => {
  assert.equal(selectNextAction([job(9, before), job(2, soon)], now).reason, 'overdue');
  assert.equal(selectNextAction([job(1, new Date(now).toISOString())], now).reason, 'overdue');
});
test('does not recommend running, failed, done, unknown or cancelled tasks', () => {
  const input = ['running', 'failed', 'done', 'queued', 'unexpected'].map((state, i) => job(i+1, before, {state}));
  input.push(job(6, before, {cancelRequestedAt: before}), null, job(7, before, {title: ' '}));
  assert.equal(selectNextAction(input, now), null);
});
test('falls back to stable ID and does not invent a deadline', () => {
  const input = [job(13, '2026-02-30T06:00:00.000Z'), job(8, '2026-12-13'), job(5, null)];
  assert.deepEqual(selectNextAction(input, now), {id:5, title:'업무 5', due:null, reason:'deadline_unset'});
  assert.equal(selectNextAction([job(9, soon), job(4, soon)], now).id, 4);
});
test('accepts valid wall time, rejecting normalized invalid inputs', () => {
  assert.equal(localDeadlineToIso('2026-12-25T18:30'), new Date('2026-12-25T18:30').toISOString());
  for (const bad of ['', '2026-02-30T18:30', '2026-03-02T24:00', '2026-03-02T10:00Z']) {
    assert.equal(localDeadlineToIso(bad), null);
  }
});

test('UX-06-3: malformed snapshots and task identifiers are not recommended', () => {
  for (const value of [null, {}, 'jobs', 5]) {
    assert.equal(selectNextAction(value, now), null);
  }
  for (const id of [0, -1, 1.5, Number.MAX_SAFE_INTEGER + 1, '1', null]) {
    assert.equal(selectNextAction([job(id, before)], now), null);
  }
  for (const clock of [NaN, Infinity, -Infinity]) {
    assert.equal(selectNextAction([job(1, before)], clock), null);
  }
});

test('UX-06-3: invalid or absent deadlines cannot outrank a confirmed deadline', () => {
  const input = [
    job(1, '2026-12-13T05:00:00+09:00'),
    job(2, '2026-12-13T05:00:00Z'),
    job(3, '2026-13-01T00:00:00.000Z'),
    job(4, undefined),
    job(5, soon)
  ];
  assert.equal(selectNextAction(input, now).id, 5);
  assert.equal(selectNextAction(input.slice(0, 4), now).due, null);
});

test('UX-06-3: advisory selection leaves frozen records and payloads unchanged', () => {
  const input = Object.freeze([
    Object.freeze({...job(1, later), payload: Object.freeze({dueAt: later})}),
    Object.freeze({...job(2, before), payload: Object.freeze({dueAt: before})})
  ]);
  const snapshot = JSON.stringify(input);
  assert.equal(selectNextAction(input, now).id, 2);
  assert.equal(JSON.stringify(input), snapshot);
  assert.equal(selectNextAction(input, now).reason, 'overdue');
});
