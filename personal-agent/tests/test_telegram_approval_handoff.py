"""Synthetic Telegram callback updates and exact staging HARU job contract only."""
import ast
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / 'server'
sys.path.insert(0, str(SERVER))
import jobs
from telegram_approval_handoff import OwnerBinding, initialize, prepare_preview, issue_buttons, handle_update


OWNER = 'token_1234567890abcdef'
OTHER = 'token_ffffffffffffffff'
NOW = 1800000000


def sent(message_id=51, user_id=101, bot_id=202, text=""):
    return {'message_id': message_id, 'date': NOW, 'chat': {'id': user_id, 'type': 'private'},
            'from': {'id': bot_id, 'is_bot': True}, 'text': text}


def callback(data, message_id=51, user_id=101, bot_id=202, text=""):
    return {'update_id': 1234, 'callback_query': {'id': 'fixture_callback', 'data': data,
            'from': {'id': user_id, 'is_bot': False}, 'message': sent(message_id, user_id, bot_id, text)}}


class TelegramApprovalHandoffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'fixture.db'
        self.con = sqlite3.connect(self.db); self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        # Copy the authoritative current jobs schema from exact pinned source, without importing or starting app.
        tree = ast.parse((SERVER / 'app.py').read_text())
        assignments = [n for n in tree.body if isinstance(n, ast.Assign) and
                       any(isinstance(t, ast.Name) and t.id == 'JOBS_REBUILD_SQL' for t in n.targets)]
        self.con.executescript(ast.literal_eval(assignments[0].value).replace('jobs_migrating', 'jobs'))
        self.con.execute('CREATE TABLE conversations(id TEXT PRIMARY KEY, owner TEXT)')
        self.con.execute('INSERT INTO conversations VALUES (?,?)', ('fixture_conv', OWNER))
        self.con.execute('INSERT INTO jobs(conversation_id,title,payload) VALUES (?,?,?)',
                         ('fixture_conv', 'synthetic review', json.dumps({'message': 'fixture', 'provider': 'none'})))
        self.con.commit(); initialize(self.con)
        self.binding = OwnerBinding(OWNER, 101, 202)
        self.action_hash = jobs.get(self.con, 1)['actionHash']
        self.preview = prepare_preview(self.con, binding=self.binding, job_id=1, expected_action_hash=self.action_hash)

    def cb(self, data, **kwargs):
        return callback(data, text=self.preview['text'], **kwargs)

    def issue(self, message_id=51, binding=None, action_hash=None, job_id=1):
        return issue_buttons(self.con, binding=binding or self.binding, sent_message=sent(message_id,text=self.preview['text']),
                             job_id=job_id, expected_action_hash=action_hash or self.action_hash, now=NOW, ttl_seconds=60)

    def button(self, response, label):
        return next(item['callback_data'] for row in response['inline_keyboard'] for item in row if item['text'] == label)

    def handle(self, update, binding=None, now=NOW+1, verified=True, con=None):
        return handle_update(con or self.con, update, binding=binding or self.binding,
                             now=now, verified_ingress=verified)

    def job_snapshot(self):
        return dict(self.con.execute('SELECT * FROM jobs WHERE id=1').fetchone())

    def test_approval_handoff_bound_to_exact_canonical_job_and_never_executes(self):
        before = self.job_snapshot(); response = self.issue()
        self.assertEqual(response['job_id'], 1)
        self.assertEqual(response['action_hash'], self.action_hash)
        self.assertFalse(response['execution_authorized'])
        data = self.button(response, '승인 검토')
        self.assertLessEqual(len(data.encode()), 64)
        report = self.handle(self.cb(data))
        self.assertEqual(report['status'], 'approval_review_required')
        self.assertEqual(report['job_id'], 1)
        self.assertEqual(report['action_hash'], self.action_hash)
        self.assertTrue(report['requires_authenticated_haru_review'])
        self.assertFalse(report['approval_granted'])
        self.assertFalse(report['execution_authorized'])
        self.assertNotIn('approvalToken', report)
        self.assertEqual(self.job_snapshot(), before)
        # Same message, all other choices are one-use too.
        for label in ('승인 검토', '수정 요청', '재개 검토', '검토 요청', '닫기'):
            result = self.handle(self.cb(self.button(response, label)))
            self.assertEqual(result['status'], 'already_consumed')
            self.assertFalse(result['execution_authorized'])

    def test_edit_resume_review_and_dismiss_are_not_job_mutations(self):
        before = self.job_snapshot()
        for number, (label, status) in enumerate((('수정 요청', 'edit_requested'),
              ('재개 검토', 'resume_review_required'), ('검토 요청', 'review_requested'), ('닫기', 'dismissed')), 51):
            response = self.issue(number)
            report = self.handle(self.cb(self.button(response, label), message_id=number))
            self.assertEqual(report['status'], status)
            self.assertFalse(report['approval_granted']); self.assertFalse(report['execution_authorized'])
        self.assertEqual(self.job_snapshot(), before)

    def test_forged_group_forwarded_inline_unverified_and_wrong_actors_never_consume(self):
        response = self.issue(); data = self.button(response, '승인 검토')
        cases = []
        for mutation in ('group', 'forward_origin', 'forward_date', 'via_bot', 'inline_message_id', 'wrong_message', 'wrong_bot', 'wrong_user', 'inaccessible', 'fake_bot_flag', 'altered_text', 'bad_token'):
            u = self.cb(data); q = u['callback_query']; m=q['message']
            if mutation=='group': m['chat']['type']='group'
            elif mutation in ('forward_origin','forward_date','via_bot'): m[mutation] = {'synthetic': True}
            elif mutation=='inline_message_id': q['inline_message_id']='synthetic'
            elif mutation=='wrong_message': m['message_id']=99
            elif mutation=='wrong_bot': m['from']['id']=303
            elif mutation=='wrong_user': q['from']['id']=999
            elif mutation=='inaccessible': m['date']=0
            elif mutation=='fake_bot_flag': m['from']['is_bot']=False
            elif mutation=='altered_text': m['text']='different preview'
            elif mutation=='bad_token': q['data']='ha1:'+('a'*32)
            cases.append((mutation,u))
        for name,u in cases:
            with self.subTest(name=name):
                result=self.handle(u)
                self.assertEqual(result['status'], 'rejected')
                self.assertNotIn('job_id', result)
        for verified in (False, 'true', 1):
            self.assertEqual(self.handle(self.cb(data),verified=verified)['status'],'rejected')
        other = OwnerBinding(OTHER,101,202)
        self.assertEqual(self.handle(self.cb(data),binding=other)['status'],'rejected')
        self.assertEqual(self.handle(self.cb(data))['status'],'approval_review_required')

    def test_expiry_and_payload_drift_require_a_new_preview(self):
        first=self.issue(); data=self.button(first,'승인 검토')
        self.assertEqual(self.handle(self.cb(data),now=NOW+60)['status'],'expired')
        second=self.issue(52); data=self.button(second,'승인 검토')
        self.con.execute('UPDATE jobs SET payload=? WHERE id=1', (json.dumps({'message':'changed','provider':'none'}),)); self.con.commit()
        self.assertEqual(self.handle(self.cb(data, message_id=52))['status'],'stale_review_required')
        self.assertEqual(self.handle(self.cb(data,message_id=52))['status'],'already_consumed')
        self.assertIsNone(self.job_snapshot()['approval_token'])
        with self.assertRaises(ValueError): self.issue(53)

    def test_no_owner_claim_adoption_and_no_running_preview(self):
        for owner in (OTHER,'local',None):
            self.con.execute('UPDATE conversations SET owner=?', (owner,)); self.con.commit()
            with self.assertRaises(ValueError): self.issue()
        self.con.execute('UPDATE conversations SET owner=?',(OWNER,));self.con.commit()
        first=self.issue(); data=self.button(first,'승인 검토')
        self.con.execute('UPDATE conversations SET owner=?',(OTHER,));self.con.commit()
        result=self.handle(self.cb(data));self.assertEqual(result['status'],'stale_review_required');self.assertNotIn('job_id',result)
        self.con.execute('UPDATE conversations SET owner=?',(OWNER,)); self.con.execute("UPDATE jobs SET state='running'");self.con.commit()
        with self.assertRaises(ValueError): self.issue(52)

    def test_bundle_is_durable_across_connections_and_cannot_be_reissued_on_same_message(self):
        first=self.issue(); data=self.button(first,'승인 검토')
        with self.assertRaises(ValueError): self.issue()
        second_con=sqlite3.connect(self.db);self.addCleanup(second_con.close); second_con.row_factory=sqlite3.Row
        self.assertEqual(self.handle(self.cb(data),con=second_con)['status'],'approval_review_required')
        self.assertEqual(self.handle(self.cb(data))['status'],'already_consumed')
        raw_tokens = [tuple(row) for row in self.con.execute('SELECT * FROM telegram_review_choices')]
        self.assertNotIn(data, repr(raw_tokens))
        self.assertNotIn(data.split(':')[1],repr(raw_tokens))

    def test_two_concurrent_buttons_consume_one_bundle_once(self):
        first=self.issue(); a=self.button(first,'승인 검토'); b=self.button(first,'수정 요청')
        barrier=threading.Barrier(2,timeout=4); results=[]; errors=[]
        def attempt(data):
            con=sqlite3.connect(self.db, timeout=4);con.row_factory=sqlite3.Row
            try:
                barrier.wait()
                results.append(self.handle(self.cb(data),con=con)['status'])
            except BaseException as exc:
                errors.append(exc)
            finally:
                con.close()
        a_thread=threading.Thread(target=attempt,args=(a,));b_thread=threading.Thread(target=attempt,args=(b,))
        a_thread.start();b_thread.start();a_thread.join(6);b_thread.join(6)
        self.assertFalse(a_thread.is_alive() or b_thread.is_alive());self.assertEqual(errors,[])
        self.assertEqual(len(results),2); self.assertEqual(results.count('already_consumed'),1)
        self.assertTrue(set(results)-{'already_consumed'} <= {'approval_review_required','edit_requested'})
        self.assertIsNone(self.job_snapshot()['approval_token'])

    def test_wrong_preview_text_never_creates_a_bundle(self):
        with self.assertRaises(ValueError):
            issue_buttons(self.con,binding=self.binding,sent_message=sent(text='not the canonical preview'),job_id=1,
                          expected_action_hash=self.action_hash,now=NOW)
        self.assertEqual(self.con.execute('SELECT count(*) FROM telegram_review_bundles').fetchone()[0],0)
        self.assertEqual(self.issue()['status'],'review_buttons_issued')

    def test_ttl_and_binding_are_strict(self):
        for ttl in (0, 1801, True, '60'):
            with self.assertRaises(ValueError):
                issue_buttons(self.con,binding=self.binding,sent_message=sent(text=self.preview['text']),job_id=1,
                              expected_action_hash=self.action_hash,now=NOW,ttl_seconds=ttl)
        self.assertEqual(self.handle(self.cb('ha1:'+('a'*32)),now=True)['status'],'rejected')
        for binding in (OwnerBinding('local',101,202), OwnerBinding(OWNER,True,202), OwnerBinding(OWNER,101,101)):
            with self.assertRaises(ValueError): self.issue(binding=binding)
        stale=sent(text=self.preview['text']);stale['date']=NOW-301
        with self.assertRaises(ValueError):
            issue_buttons(self.con,binding=self.binding,sent_message=stale,job_id=1,
                          expected_action_hash=self.action_hash,now=NOW)


if __name__=='__main__': unittest.main()
