"""PR #5 runtime/provider policy over real synthetic loopback HTTP and worker paths.

The development pilot has its own gate and is exercised with fake transport;
these tests never call a real provider or access an existing database.
"""
from contextlib import closing
import http.client
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app
import collaboration_host
import collaboration_pilot
import jobs
import providers
import worker


class RuntimeLocalOnly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / 'fixture.db'
        self.calls = []
        self.response = 'synthetic answer'
        env = {
            'HARU_DB': str(db), 'HARU_HMAC_KEY_PATH': str(Path(tmp.name) / 'fixture.hmac'),
            'HARU_TOKEN': 'fixture-token', 'HARU_ALLOW_EXTERNAL': '1',
            'HARU_DEV_FREE_ONLY_CONFIRMED': '1', 'HARU_ENABLE_RESEARCH': '0',
            'GEMINI_API_KEY': 'dummy-gemini', 'GROQ_API_KEY': 'dummy-groq',
            'OPENROUTER_API_KEY': 'dummy-router', 'OLLAMA_HOST': 'http://127.0.0.1:59999',
            'OLLAMA_MODEL': 'fixture-local',
        }
        for p in (patch.dict(os.environ, env, clear=True), patch.object(app, 'DB_PATH', db),
                  patch.object(providers, '_post_json', side_effect=self.fake_post),
                  patch.object(providers, '_open_stream', side_effect=self.fake_stream),
                  patch.object(providers, '_get_json', return_value={'models': [{'name': 'fixture-local'}]})):
            p.start()
            self.addCleanup(p.stop)
        app.init_db()
        self.server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 4)
        self.addCleanup(self.server.shutdown)

    def fake_post(self, url, payload, headers, **kwargs):
        # The provider implementations and their serialization are real; the
        # last transport boundary is fake and records which one was reached.
        self.calls.append(('post', url))
        if url.startswith('https://generativelanguage.googleapis.com/'):
            return {'candidates': [{'content': {'parts': [{'text': self.response}]}}],
                    'usageMetadata': {'promptTokenCount': 1, 'candidatesTokenCount': 1}}
        if url.startswith(('https://api.groq.com/', 'https://openrouter.ai/')):
            return {'choices': [{'message': {'content': self.response}}],
                    'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}
        if url == 'http://127.0.0.1:59999/api/chat':
            return {'message': {'content': self.response}, 'done': True,
                    'prompt_eval_count': 1, 'eval_count': 1}
        raise AssertionError('unexpected transport')

    def fake_stream(self, url, payload, headers, **kwargs):
        self.calls.append(('stream', url))
        if url.startswith(('https://api.groq.com/', 'https://openrouter.ai/')):
            return io.BytesIO(b'data: {"choices":[{"delta":{"content":"synthetic answer"}}]}\n'
                              b'data: [DONE]\n')
        if url == 'http://127.0.0.1:59999/api/chat':
            return io.BytesIO(b'{"message":{"content":"synthetic answer"},"done":false}\n'
                              b'{"done":true,"prompt_eval_count":1,"eval_count":1}\n')
        raise AssertionError('unexpected transport')

    def request(self, route, body=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            conn.request('GET' if body is None else 'POST', route,
                         None if body is None else json.dumps(body),
                         {'Authorization': 'Bearer fixture-token', 'Content-Type': 'application/json'})
            res = conn.getresponse()
            raw = res.read()
            return res.status, (json.loads(raw) if 'application/json' in
                                (res.getheader('Content-Type') or '') else raw)
        finally:
            conn.close()

    def test_runtime_unreachable_does_not_suggest_enabling_dev_external_api(self):
        context = {'messages': []}
        with patch.object(providers, 'ollama_status', return_value={'reachable': False, 'models': []}):
            for call in (lambda: providers.runtime_chat(context),
                         lambda: next(providers.runtime_stream_chat(context))):
                with self.assertRaises(providers.ProviderError) as raised:
                    call()
                self.assertEqual(raised.exception.code, providers.LOCAL_UNREACHABLE_CODE)
                self.assertEqual(raised.exception.status, 503)
                self.assertNotIn('HARU_ALLOW_EXTERNAL', str(raised.exception))
                self.assertIn('ollama', str(raised.exception))
        self.assertEqual(self.calls, [])

    def test_native_chat_blocks_external_selection_with_legacy_flag_and_keys(self):
        for name in ('gemini', 'groq', 'openrouter'):
            with self.subTest(provider=name):
                status, body = self.request('/api/chat', {'message': 'synthetic user text', 'provider': name})
                self.assertEqual((status, body.get('code')), (400, 'external_not_allowed'))
        self.assertEqual(self.calls, [])

    def test_v1_rejects_external_model_before_stream_or_nonstream_transport(self):
        for name in ('gemini', 'groq', 'openrouter'):
            for streaming in (False, True):
                with self.subTest(provider=name, streaming=streaming):
                    status, body = self.request('/v1/chat/completions', {
                        'model': name, 'stream': streaming,
                        'messages': [{'role': 'user', 'content': 'synthetic'}]})
                    self.assertEqual(status, 403)
                    self.assertEqual(body['error']['code'], 'policy_blocked')
        self.assertEqual(self.calls, [])

    def test_v1_external_default_is_blocked_even_without_explicit_provider(self):
        with patch.dict(os.environ, {'HARU_PROVIDER': 'gemini'}):
            status, body = self.request('/v1/chat/completions', {
                'model': 'haru', 'messages': [{'role': 'user', 'content': 'synthetic'}]})
        self.assertEqual(status, 403)
        self.assertEqual(body['error']['code'], 'policy_blocked')
        self.assertEqual(self.calls, [])

    def test_health_reports_runtime_external_disabled_and_local_chat_still_works(self):
        status, health = self.request('/api/health')
        self.assertEqual(status, 200)
        self.assertIs(health['policy']['externalAllowed'], False)
        status, got = self.request('/api/chat', {'provider': 'ollama', 'message': 'synthetic local'})
        self.assertEqual(status, 200)
        self.assertEqual((got['reply'], got['provider']), (self.response, 'ollama'))
        self.assertEqual(self.calls, [('post', 'http://127.0.0.1:59999/api/chat')])

    def test_v1_local_stream_preserves_normal_response(self):
        status, body = self.request('/v1/chat/completions', {
            'model': 'ollama', 'stream': True,
            'messages': [{'role': 'user', 'content': 'synthetic local stream'}]})
        self.assertEqual(status, 200)
        self.assertIn(b'synthetic answer', body)
        self.assertIn(b'data: [DONE]', body)
        self.assertEqual(self.calls, [('stream', 'http://127.0.0.1:59999/api/chat')])

    def test_approved_generation_worker_cannot_send_external_model(self):
        with closing(app.connect()) as con, con:
            job, _ = jobs.create(con, message='synthetic job', payload={'provider': 'gemini'})
        with closing(app.connect()) as con, con:
            _, token, digest = jobs.approve(con, job['id'], job['actionHash'])
        with closing(app.connect()) as con, con:
            jobs.run(con, job['id'], token, digest)
        with closing(app.connect()) as con, con:
            self.assertEqual(worker.claim(con), job['id'])
        result = worker.process(job['id'], timeout=3)
        self.assertEqual(result, 'failed')
        with closing(app.connect()) as con, con:
            row = con.execute('SELECT state, result, approval_token FROM jobs WHERE id=?', (job['id'],)).fetchone()
            self.assertEqual(row['state'], 'failed')
            self.assertFalse(row['result'])
            self.assertIsNone(row['approval_token'])
        self.assertEqual(self.calls, [])

    def test_approved_local_generation_worker_still_finishes(self):
        with closing(app.connect()) as con, con:
            job, _ = jobs.create(con, message='synthetic local job', payload={'provider': 'ollama'})
        with closing(app.connect()) as con, con:
            _, token, digest = jobs.approve(con, job['id'], job['actionHash'])
        with closing(app.connect()) as con, con:
            jobs.run(con, job['id'], token, digest)
        with closing(app.connect()) as con, con:
            self.assertEqual(worker.claim(con), job['id'])
        self.assertEqual(worker.process(job['id'], timeout=3), 'done')
        with closing(app.connect()) as con, con:
            row = con.execute('SELECT state, result FROM jobs WHERE id=?', (job['id'],)).fetchone()
            self.assertEqual(tuple(row), ('done', self.response))
        self.assertEqual(self.calls, [('stream', 'http://127.0.0.1:59999/api/chat')])

    def test_separately_gated_development_pilot_keeps_its_synthetic_transport(self):
        bridge = collaboration_host.ProviderBridge(providers)
        with patch.dict(os.environ, {'HARU_DEV_FREE_ONLY_CONFIRMED': '0'}):
            with self.assertRaises(PermissionError):
                bridge('gemini', [{'role': 'user', 'content': collaboration_pilot.TASK}])
        self.assertEqual(self.calls, [])
        got = bridge('gemini', [{'role': 'user', 'content': collaboration_pilot.TASK}])
        self.assertEqual(got, self.response)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], 'post')
        self.assertTrue(self.calls[0][1].startswith('https://generativelanguage.googleapis.com/'))


if __name__ == '__main__':
    unittest.main()
