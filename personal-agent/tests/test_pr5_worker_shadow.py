"""PR #5 observation-only port: do not stage, approve or execute model proposals."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app
import jobs
import worker

class WorkerShadowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / 'job.db'
        for p in (patch.object(app, 'DB_PATH', db), patch.dict(os.environ, {
            'HARU_DB': str(db), 'HARU_HMAC_KEY_PATH': str(Path(tmp.name) / 'hmac'),
            'HARU_ALLOW_EXTERNAL': '0', 'HARU_ENABLE_RESEARCH': '0'})):
            p.start(); self.addCleanup(p.stop)
        app.init_db()
    def proposal(self, intent, slots):
        return json.dumps({'intent':intent,'slots':slots,'need_confirm':False,'abstain_reason':None},ensure_ascii=False)
    def run_job(self, message, reply):
        with app.connect() as con:
            job,_ = jobs.create(con, message=message, payload={'message':message})
        with app.connect() as con:
            _,token,digest = jobs.approve(con, job['id'], job['actionHash'])
        with app.connect() as con:
            jobs.run(con, job['id'], token, digest)
        with app.connect() as con:
            self.assertEqual(worker.claim(con),job['id'])
        result=worker.process(job['id'],chat=lambda *_a,**_k:{'reply':reply,'provider':'synthetic','model':'fixture'},timeout=3)
        self.assertEqual(result,'done')
        with app.connect() as con:
            row=con.execute('SELECT state,evidence,approval_token,approval_consumed_at,result FROM jobs WHERE id=?',(job['id'],)).fetchone()
            self.assertEqual(row['state'],'done');self.assertIsNone(row['approval_token']);self.assertIsNotNone(row['approval_consumed_at']);self.assertEqual(row['result'],reply)
            self.assertEqual(con.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
            return json.loads(row['evidence'])
    def test_schedule_proposal_is_audited_but_never_executed(self):
        reply=self.proposal('schedule_create',{'title':'SYNTHETIC_PRIVATE_TITLE','datetime':'2030-01-01T10:00:00+09:00'})
        evidence=self.run_job('합성 일정 요청',reply)
        self.assertEqual(evidence.get('guard'),{'mode':'shadow','action':'abstain','reason':'condition_not_verified','conditionVerified':False,'evidenceVerified':False})
        self.assertNotIn('SYNTHETIC_PRIVATE_TITLE',json.dumps(evidence))
    def test_exact_memo_evidence_never_approves_model(self):
        app.add_memory('합성 근거값',consent=1)
        e=self.run_job('메모 검색: 합성 근거값',self.proposal('memo_search',{'query':'합성 근거값'}))
        self.assertEqual(e.get('guard',{}).get('reason'),'confidence_not_calibrated')
        self.assertTrue(e['guard']['conditionVerified']);self.assertTrue(e['guard']['evidenceVerified']);self.assertEqual(e['guard']['action'],'abstain')
        self.assertNotIn('합성 근거값',json.dumps(e,ensure_ascii=False))
    def test_invalid_json_is_shadow_only(self):
        e=self.run_job('테스트','{broken');self.assertEqual(e.get('guard',{}).get('reason'),'invalid_json')
    def test_plain_answer_preserves_contract(self):
        e=self.run_job('테스트','ordinary answer');self.assertNotIn('guard',e)

if __name__=='__main__':unittest.main()
