import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const source = readFileSync(new URL('../app/js/api.js', import.meta.url));
const {canApproveJob, approveAndRun} = await import('data:text/javascript;base64,' + source.toString('base64'));
const hash = 'a'.repeat(64);
const job = {id: 1, state: 'pending_approval', summary: 'fixture', actionHash: hash};

test('UX-10-3: only a primitive canonical hash is eligible', () => {
  assert.equal(canApproveJob(job), true);
  for (const actionHash of [[hash], [[hash]], new String(hash), null, hash.toUpperCase(), hash + '0']) {
    assert.equal(canApproveJob({...job, actionHash}), false);
  }
});

test('UX-10-3: malformed hashes are rejected without coercion', () => {
  const actionHash = {toString() { throw Error('unexpected conversion'); }};
  assert.equal(canApproveJob({...job, actionHash}), false);
});

test('UX-10-3: invalid hashes stop before any approval request', async t => {
  const send = t.mock.method(globalThis, 'fetch', async () => {
    throw Error('unexpected request');
  });
  await assert.rejects(approveAndRun('https://fixture.invalid', {...job, actionHash: [hash]}),
    /검증된 승인 대상/);
  assert.equal(send.mock.callCount(), 0);
});
