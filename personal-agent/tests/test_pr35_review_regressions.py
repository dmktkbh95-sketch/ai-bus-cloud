"""Loopback-only checks for the HARU consolidation review findings."""
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
import sqlite3
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app
import memory
import tools
import worker


class ReviewRegressions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        db = patch.object(app, 'DB_PATH', Path(self.temp.name) / 'isolated.db')
        db.start()
        self.addCleanup(db.stop)
        env = patch.dict(os.environ, {
            'HARU_TOKEN': 'fixture-only-token',
            'HARU_HMAC_KEY_PATH': str(Path(self.temp.name) / 'fixture.hmac'),
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        app.init_db()
        self.http = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        thread = Thread(target=self.http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def request(self, verb, path, headers=None, body=None):
        with closing(HTTPConnection('127.0.0.1', self.http.server_port, timeout=4)) as c:
            c.request(verb, path, body=body, headers=headers or {})
            x = c.getresponse()
            return x.status, dict(x.getheaders()), x.read()

    def test_idle_worker_and_health_close_connections_each_poll(self):
        opened = []
        original = app.connect

        def track_connection():
            connection = original()
            opened.append(connection)
            return connection

        with patch.object(app, 'connect', side_effect=track_connection):
            self.assertIsNone(worker.Worker().claim_once())
            self.assertEqual(app.db_summary()['jobs'], 0)
        self.assertEqual(len(opened), 2)
        for connection in opened:
            with self.assertRaisesRegex(sqlite3.ProgrammingError, 'closed database'):
                connection.execute('SELECT 1')

    def test_allowed_mobile_preflight_can_save_persona(self):
        origin = {'Origin': 'capacitor://localhost'}
        s, h, _ = self.request('OPTIONS', '/api/persona', {
            **origin, 'Access-Control-Request-Method': 'PUT',
            'Access-Control-Request-Headers': 'x-haru-token,content-type',
        })
        self.assertEqual(s, 204)
        self.assertEqual(h.get('Access-Control-Allow-Origin'), origin['Origin'])
        self.assertIn('PUT', h.get('Access-Control-Allow-Methods', '').replace(' ', '').split(','))
        s, _, b = self.request('PUT', '/api/persona', {
            **origin, 'Content-Type': 'application/json', 'X-Haru-Token': 'fixture-only-token',
        }, json.dumps({'theme': 'dark'}))
        self.assertEqual(s, 200, b)

    def test_preflight_does_not_allow_untrusted_origins(self):
        s, headers, _ = self.request('OPTIONS', '/api/persona', {
            'Origin': 'https://unrelated.example', 'Access-Control-Request-Method': 'PUT',
        })
        self.assertEqual(s, 403)
        self.assertNotIn('Access-Control-Allow-Origin', headers)

    def test_tokenless_host_and_origin_reject_dns_rebinding(self):
        port = self.http.server_port
        with patch.dict(os.environ, {'HARU_TOKEN': ''}):
            hostile = {'Host': 'attacker.example:%d' % port,
                       'Origin': 'http://attacker.example:%d' % port}
            for verb in ('GET', 'OPTIONS'):
                with self.subTest(verb=verb):
                    status, headers, _ = self.request(verb, '/api/health', hostile)
                    self.assertEqual(status, 403)
                    self.assertNotIn('Access-Control-Allow-Origin', headers)
            status, headers, _ = self.request('POST', '/api/jobs', {
                **hostile, 'Content-Type': 'application/json',
            }, json.dumps({'title': 'should never be created'}))
            self.assertEqual(status, 403)
            self.assertNotIn('Access-Control-Allow-Origin', headers)
            self.assertEqual(app.db_summary()['jobs'], 0)

            localhost = {'Host': '127.0.0.1:%d' % port,
                         'Origin': 'http://127.0.0.1:%d' % port}
            status, headers, _ = self.request('GET', '/api/health', localhost)
            self.assertEqual(status, 200)
            self.assertEqual(headers.get('Access-Control-Allow-Origin'), localhost['Origin'])
            status, headers, _ = self.request('GET', '/api/health', {
                **localhost, 'Origin': 'http://attacker.example:%d' % port,
            })
            self.assertEqual(status, 403)
            self.assertNotIn('Access-Control-Allow-Origin', headers)
            for host in ('localhost.attacker.example:%d' % port,
                         'localhost:bad', 'attacker@localhost:%d' % port):
                with self.subTest(host=host):
                    status, _, _ = self.request('GET', '/api/health', {'Host': host})
                    self.assertEqual(status, 403)

    def test_explicit_origin_and_authenticated_external_host(self):
        port = self.http.server_port
        with patch.dict(os.environ, {
            'HARU_TOKEN': '',
            'HARU_ORIGINS': 'https://dashboard.example',
        }):
            status, headers, _ = self.request('GET', '/api/health', {
                'Host': 'localhost:%d' % port, 'Origin': 'https://dashboard.example',
            })
            self.assertEqual(status, 200)
            self.assertEqual(headers.get('Access-Control-Allow-Origin'),
                             'https://dashboard.example')
        status, headers, _ = self.request('GET', '/api/health', {
            'Host': 'dashboard.example:%d' % port,
            'Origin': 'http://dashboard.example:%d' % port,
            'X-Haru-Token': 'fixture-only-token',
        })
        self.assertEqual(status, 200)
        self.assertEqual(headers.get('Access-Control-Allow-Origin'),
                         'http://dashboard.example:%d' % port)
        self.assertTrue(app.local_host_header('[::1]:%d' % port))

    def test_export_includes_all_memories_without_widening_interactive_list(self):
        with closing(app.connect()) as db, db:
            for i in range(201):
                memory.add(db, 'fixture memory %03d' % i)
            self.assertEqual(len(memory.list_recent(db, limit=500)), 200)
        self.assertEqual(self.request('GET', '/api/export')[0], 401)
        s, _, b = self.request('GET', '/api/export', {'X-Haru-Token': 'fixture-only-token'})
        self.assertEqual(s, 200, b)
        exported = json.loads(b)
        self.assertEqual(len(exported['memories']), 201)
        expected = {'fixture memory %03d' % i for i in range(201)}
        self.assertEqual({row['body'] for row in exported['memories']}, expected)

    def test_conversation_history_returns_newest_window_chronologically(self):
        for i in range(101):
            app.save_exchange('review-window', 'question-%03d' % i,
                              'reply-%03d' % i, 'fixture', 'fixture')
        auth = {'X-Haru-Token': 'fixture-only-token'}
        s, _, b = self.request('GET', '/api/conversations/review-window/messages', auth)
        self.assertEqual(s, 200, b)
        messages = json.loads(b)['messages']
        self.assertEqual(len(messages), 200)
        self.assertEqual(messages[0]['content'], 'question-001')
        self.assertEqual(messages[-1]['content'], 'reply-100')
        self.assertEqual([m['id'] for m in messages],
                         sorted(m['id'] for m in messages))
        s, _, b = self.request('GET', '/api/conversations/review-window/messages?limit=3', auth)
        self.assertEqual(s, 200, b)
        self.assertEqual([m['content'] for m in json.loads(b)['messages']],
                         ['reply-099', 'question-100', 'reply-100'])

    def test_tool_optional_date_accepts_valid_text_or_absence_only(self):
        for value in (123, None, {'weekday': 'Monday'}, ['Monday']):
            with self.subTest(value=value):
                mock_reply = json.dumps({'tool': 'create_task', 'arguments': {
                    'text': 'synthetic task', 'due_at': value,
                }})
                parsed = tools.parse(mock_reply)
                self.assertEqual(parsed['calls'], [])
                self.assertEqual(parsed['cleaned'], mock_reply)
                self.assertEqual(parsed['ignored'][0]['reason'], 'invalid_due_at')
        for args in ({'text': 'synthetic task'},
                     {'text': 'synthetic task', 'due_at': ' 2026-12-10T09:00:00+09:00 '}):
            valid, problem = tools.validate('create_task', args)
            self.assertIsNone(problem)
            if 'due_at' in args:
                self.assertEqual(valid['due_at'], args['due_at'].strip())


if __name__ == '__main__':
    unittest.main()
