"""No network provider or real calendar; verifies the local approval boundary."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import app  # noqa: E402
import approvals  # noqa: E402
import jobs  # noqa: E402
from guard.guarded_dispatch import TrustedContext  # noqa: E402

READY = TrustedContext(condition_ok=True, has_evidence=True, abstain_prob=0.1,
                       calibrated_threshold=0.5, allow_auto_read=False)


def proposal(intent='schedule_create', slots=None):
    slots = slots if slots is not None else {'title': '합성 일정', 'datetime': '2026-12-07T15:00:00+09:00'}
    return json.dumps({'intent': intent, 'slots': slots, 'need_confirm': False,
                       'abstain_reason': None}, ensure_ascii=False)


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = app.DB_PATH
        app.DB_PATH = Path(self.tmp.name) / 'app.db'
        app.init_db()

    def tearDown(self):
        app.DB_PATH = self.old_db
        self.tmp.cleanup()

    def create(self, request_id='req-1'):
        with app.connect() as con:
            return jobs.create(con, message='합성 작업', request_id=request_id)[0]['id']

    def stage(self, job_id, value=None, trusted=READY):
        with app.connect() as con:
            return approvals.stage_action(con, job_id, value or proposal(), trusted)

    def approve(self, job_id, digest, actor='test-owner', now=100):
        with app.connect() as con:
            return approvals.approve(con, job_id, digest, actor, now=now)

    def run_local(self, job_id, token, actor='test-owner', now=101):
        with app.connect() as con:
            return approvals.run_local(con, job_id, token, actor, now=now)

    def test_guard_rejects_unverified_and_external(self):
        job_id = self.create()
        with self.assertRaises(jobs.JobError):
            self.stage(job_id, trusted=TrustedContext())
        with self.assertRaises(jobs.JobError):
            self.stage(job_id, proposal('external_send', {'recipient': '누군가', 'body': '안녕'}))
        with app.connect() as con:
            self.assertEqual(jobs.get(con, job_id)['state'], 'queued')
            self.assertEqual(con.execute('SELECT COUNT(*) FROM job_actions').fetchone()[0], 0)

    def test_approval_one_time_persistence_and_no_state_bypass(self):
        job_id = self.create()
        staged = self.stage(job_id)
        self.assertEqual(staged['state'], 'pending_approval')
        self.assertEqual(staged['summary'], '내부 일정 등록')
        self.assertNotIn('approvalToken', staged)
        with app.connect() as con:
            with self.assertRaises(jobs.JobError):
                jobs.set_state(con, job_id, 'running')
        with self.assertRaises(jobs.JobError):
            self.approve(job_id, 'b' * 64)
        granted = self.approve(job_id, staged['actionHash'])
        with self.assertRaises(jobs.JobError):
            self.approve(job_id, staged['actionHash'])
        for actor, token in (('other', granted['approvalToken']), ('test-owner', 'bad-token-value')):
            with self.assertRaises(jobs.JobError):
                self.run_local(job_id, token, actor)
        with self.assertRaises(jobs.JobError):
            self.run_local(job_id, granted['approvalToken'], now=400)
        done = self.run_local(job_id, granted['approvalToken'], now=101)
        self.assertEqual(done['state'], 'done')
        with self.assertRaises(jobs.JobError):
            self.run_local(job_id, granted['approvalToken'])
        with app.connect() as con:  # Fresh connection simulates server restart.
            self.assertEqual(con.execute('SELECT COUNT(*) FROM local_schedules WHERE active=1').fetchone()[0], 1)
            self.assertEqual(jobs.get(con, job_id)['state'], 'done')
            self.assertIsNotNone(con.execute('SELECT consumed_at FROM job_approvals WHERE job_id=?', (job_id,)).fetchone()[0])

    def test_content_tamper_and_request_id_conflict(self):
        job_id = self.create()
        staged = self.stage(job_id)
        token = self.approve(job_id, staged['actionHash'])['approvalToken']
        with app.connect() as con:
            con.execute('UPDATE job_actions SET action_json=? WHERE job_id=?',
                        (json.dumps({'jobId': job_id, 'intent': 'schedule_cancel', 'slots': {'target':'합성 일정'}}), job_id))
        with self.assertRaises(jobs.JobError):
            self.run_local(job_id, token)
        with app.connect() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM local_schedules').fetchone()[0], 0)
            with self.assertRaises(jobs.JobError):
                jobs.create(con, message='다른 내용', request_id='req-1')

    def test_idempotency_binds_payload(self):
        with app.connect() as con:
            jobs.create(con, message='합성', request_id='same', payload={'parameter': 'A'})
        with app.connect() as con:
            with self.assertRaises(jobs.JobError) as caught:
                jobs.create(con, message='합성', request_id='same', payload={'parameter': 'B'})
            self.assertEqual(caught.exception.status, 409)

    def test_concurrent_one_execution(self):
        job_id = self.create()
        token = self.approve(job_id, self.stage(job_id)['actionHash'])['approvalToken']
        results = []

        def worker():
            try:
                results.append(self.run_local(job_id, token)['state'])
            except jobs.JobError as exc:
                results.append(exc.status)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertCountEqual(results, ['done', 409])
        with app.connect() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM local_schedules').fetchone()[0], 1)

    def test_http_requires_auth_and_token_for_approval(self):
        job_id = self.create()
        staged = self.stage(job_id)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        previous = os.environ.get('HARU_TOKEN')
        os.environ['HARU_TOKEN'] = 'only-test-secret'
        base = 'http://127.0.0.1:' + str(self.server.server_address[1])

        def post(path, body, auth=None):
            headers={'content-type':'application/json'}
            if auth: headers['X-Haru-Token']=auth
            req=urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers, method='POST')
            try:
                with urllib.request.urlopen(req, timeout=5) as response:
                    return response.status, json.load(response)
            except urllib.error.HTTPError as err:
                return err.code, json.loads(err.read())

        try:
            endpoint=f'/api/jobs/{job_id}'
            self.assertEqual(post(endpoint+'/approve', {'expectedActionHash':staged['actionHash']})[0], 401)
            status, approved=post(endpoint+'/approve', {'expectedActionHash':staged['actionHash']}, 'only-test-secret')
            self.assertEqual(status, 200)
            self.assertEqual(post(endpoint+'/state', {'state':'running'}, 'only-test-secret')[0], 409)
            status, result=post(endpoint+'/run', {'approvalToken':approved['approvalToken']}, 'only-test-secret')
            self.assertEqual((status, result['job']['state']), (200, 'done'))
            self.assertEqual(post(endpoint+'/run', {'approvalToken':approved['approvalToken']}, 'only-test-secret')[0], 409)
            request=urllib.request.Request(base+'/api/schedules', headers={'X-Haru-Token':'only-test-secret'})
            with urllib.request.urlopen(request, timeout=5) as response:
                listing=json.load(response)
            self.assertEqual((listing['scope'], len(listing['schedules']), listing['schedules'][0]['title']),
                             ('haru_local_only', 1, '합성 일정'))
        finally:
            self.server.shutdown(); self.server.server_close(); thread.join(timeout=5)
            if previous is None: os.environ.pop('HARU_TOKEN', None)
            else: os.environ['HARU_TOKEN']=previous


if __name__ == '__main__':
    unittest.main()
