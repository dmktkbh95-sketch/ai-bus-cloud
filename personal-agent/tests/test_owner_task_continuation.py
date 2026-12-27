"""Synthetic offline relay continuation, no actual bot/provider/queue."""
import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from owner_task_continuation import remember_verified_result, propose_continuation, recheck_continuation

OWNER='token_'+'1'*16
OTHER='token_'+'2'*16


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def receipt(job, revision=1):
    return dict(jobId=job, revision=revision, state='done', requestSha256=digest(f'request:{job}'),
                resultSha256=digest(f'synthetic-result:{job}:{revision}'),
                evidenceSha256=digest(f'evidence:{job}:{revision}'))


class TestContinuation(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'refs.sqlite3'
        self.con=sqlite3.connect(self.path); self.addCleanup(self.con.close)
        self.allowed={}
        self.calls=[]

    def verifier(self, scope):
        def verify_owned(job_id, candidate):
            self.calls.append((scope, job_id, candidate['revision']))
            return self.allowed.get((scope, job_id, candidate['revision'])) == candidate
        return verify_owned

    def record(self, job, alias='가상브랜드', revision=1, scope=OWNER):
        r=receipt(job,revision);self.allowed[(scope,job,revision)]=r.copy()
        return remember_verified_result(self.con,scope,alias,r,self.verifier(scope))

    def propose(self,text,scope=OWNER):
        return propose_continuation(self.con,scope,text,self.verifier(scope))

    def test_e2e_reopen_verified_prior_result_and_propose_only(self):
        self.record(101)
        self.con.close();self.con=sqlite3.connect(self.path);self.addCleanup(self.con.close)
        before=self.path.read_bytes();self.calls.clear()
        outcome=self.propose('가상브랜드 건 이어서 해')
        self.assertEqual(outcome['state'],'pending_approval')
        p=outcome['proposal'];self.assertEqual(p['sourceJobId'],101)
        self.assertEqual(p['sourceRevision'],1)
        self.assertEqual(p['resultRefs'],[receipt(101)])
        self.assertFalse(outcome['executionAuthorized']);self.assertFalse(outcome['approvalIssued'])
        self.assertFalse(outcome['jobCreated']);self.assertFalse(outcome['contentIndependentlyVerified'])
        self.assertNotIn('가상브랜드',str(outcome));self.assertNotIn(OWNER,str(outcome))
        self.assertEqual(self.calls,[(OWNER,101,1)])
        self.assertTrue(recheck_continuation(self.con,OWNER,p,self.verifier(OWNER)))
        self.assertEqual(before,self.path.read_bytes())
        schema=self.con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        self.assertEqual(schema,[('continuation_refs_v1',)])

    def test_exact_ambiguous_and_cross_owner(self):
        self.record(101);self.record(202);self.record(303,scope=OTHER)
        ambiguous=self.propose('가상브랜드 건 이어서 해줘')
        self.assertEqual(ambiguous['state'],'ambiguous')
        self.assertEqual(ambiguous['candidateJobIds'],[101,202]);self.assertIsNone(ambiguous['proposal'])
        self.assertEqual(self.propose('/continue 202')['proposal']['sourceJobId'],202)
        self.assertEqual(self.propose('/continue 303')['state'],'not_found')
        self.assertEqual(self.propose('/continue 가상')['state'],'not_found')
        self.assertEqual(self.propose('이어서 해')['state'],'clarification_required')
        self.assertEqual(self.propose('"가상브랜드 건 이어서 해"')['state'],'unrecognized')

    def test_reverification_and_stale_candidate(self):
        self.record(101);p=self.propose('/continue 101')['proposal']
        self.record(101,revision=2)
        self.assertFalse(recheck_continuation(self.con,OWNER,p,self.verifier(OWNER)))
        p2=self.propose('/continue 101')['proposal'];self.assertEqual(p2['sourceRevision'],2)
        self.assertEqual(len(p2['resultRefs']),2)
        self.allowed.pop((OWNER,101,1))
        self.assertEqual(self.propose('/continue 101')['state'],'unverified')
        self.assertFalse(recheck_continuation(self.con,OWNER,p2,self.verifier(OWNER)))

    def test_append_bound_idempotency_and_conflicts(self):
        self.record(101);self.record(101)
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM continuation_refs_v1').fetchone()[0],1)
        for rev in range(2,7):self.record(101,revision=rev)
        p=self.propose('/continue 101')['proposal'];self.assertTrue(p['historyTruncated'])
        self.assertEqual([r['revision'] for r in p['resultRefs']],[3,4,5,6])
        bad=receipt(101,8);self.allowed[(OWNER,101,8)]=bad.copy()
        with self.assertRaises(ValueError):remember_verified_result(self.con,OWNER,'가상브랜드',bad,self.verifier(OWNER))
        bad=receipt(101,6);bad['resultSha256']=digest('changed');self.allowed[(OWNER,101,6)]=bad.copy()
        with self.assertRaises(ValueError):remember_verified_result(self.con,OWNER,'가상브랜드',bad,self.verifier(OWNER))

    def test_unverified_never_creates_history_and_read_does_not_write(self):
        self.assertEqual(self.propose('/continue 1')['state'],'not_found')
        self.assertEqual(self.con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),[])
        with self.assertRaises(ValueError):remember_verified_result(self.con,OWNER,'가상브랜드',receipt(1),self.verifier(OWNER))
        self.assertEqual(self.con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),[])
        r=receipt(1);r['state']='failed';self.allowed[(OWNER,1,1)]=r.copy()
        with self.assertRaises(ValueError):remember_verified_result(self.con,OWNER,'가상브랜드',r,self.verifier(OWNER))
        self.assertEqual(self.propose('/continue')['state'],'clarification_required')
        self.assertEqual(self.propose('일반 업무 텍스트')['state'],'unrecognized')

    def test_public_command_cannot_smuggle_proposal_and_callback_errors_fail_closed(self):
        self.record(1)
        self.assertEqual(self.propose('/continue 1; /approve')['state'],'clarification_required')
        self.assertEqual(self.propose('가상브랜드 건 이어서 해 조건부')['state'],'unrecognized')
        def broken(*_):raise RuntimeError('synthetic private callback failure')
        self.assertEqual(propose_continuation(self.con,OWNER,'/continue 1',broken)['state'],'unverified')
        p=self.propose('/continue 1')['proposal'];p['sourceRevision']=2
        self.assertFalse(recheck_continuation(self.con,OWNER,p,self.verifier(OWNER)))


    def test_alias_unicode_normalization_matches(self):
        import unicodedata
        self.record(101,alias='가상 브랜드')
        outcome=self.propose(unicodedata.normalize('NFD','가상  브랜드')+' 건 이어서 해')
        self.assertEqual(outcome['state'],'pending_approval')
        self.assertEqual(outcome['proposal']['sourceJobId'],101)

    def test_ambiguous_candidates_are_reverified(self):
        self.record(101);self.record(202);self.allowed.clear()
        outcome=self.propose('가상브랜드 건 이어서 해')
        self.assertEqual(outcome['state'],'unverified');self.assertEqual(outcome['candidateJobIds'],[])

if __name__=='__main__':unittest.main()
