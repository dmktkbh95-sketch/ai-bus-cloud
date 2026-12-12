import test from 'node:test';
import assert from 'node:assert/strict';
import { offlineRequest } from './offline.mjs';
globalThis.fetch = () => { throw Error('network forbidden'); };
test('offline path opens, shows local reply and blocks side effects', async () => {
  assert.equal((await offlineRequest('/api/health')).app, 'haru');
  for (const path of ['/api/jobs/1/run', '/api/jobs/1/approve', '/api/jobs', '/api/memories']) {
    await assert.rejects(offlineRequest(path, 'POST', {}), /오프라인/);
  }
  await assert.rejects(offlineRequest('https://example.com'), /오프라인/);
  const c = await offlineRequest('/api/chat', 'POST', {message:'테스트'});
  const {messages}=await offlineRequest('/api/conversations/'+c.conversationId+'/messages');
  assert.equal(messages[0].content, '테스트');
  assert.match(messages[1].content, /예시 응답/);
});
