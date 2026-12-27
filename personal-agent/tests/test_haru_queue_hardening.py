import hashlib, json, sqlite3, tempfile, unittest, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from haru_queue_hardening import FencedQueue, verify_manifest, recovery_advice

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'q.db'; self.q=FencedQueue(self.path)
    def tearDown(self):self.q.close(); self.tmp.cleanup()
    def test_idempotent_no_overwrite(self):
        self.assertTrue(self.q.enqueue('a',{'x':1},1)); t=self.q.claim('w')
        self.assertTrue(self.q.finish('a','w',t['fence'],status='SUCCEEDED',receipt='a'*64))
        self.assertFalse(self.q.enqueue('a',{'x':1},1)); self.assertEqual(self.q.state('a'),('SUCCEEDED',1))
        with self.assertRaises(ValueError):self.q.enqueue('a',{'x':2},1)
    def test_concurrent_claim(self):
        self.q.enqueue('a',{},0); self.q.enqueue('b',{},1)
        def claim(i):
            q=FencedQueue(self.path)
            try:return q.claim('worker'+str(i))
            finally:q.close()
        with ThreadPoolExecutor(max_workers=2) as ex: result=list(ex.map(claim,range(2)))
        self.assertEqual(sum(x is not None for x in result),1)
    def test_expired_hold_across_restart(self):
        self.q.enqueue('a',{},0); self.q.enqueue('b',{},1); t=self.q.claim('w')
        with self.q.conn:self.q.conn.execute("UPDATE queue_v2 SET deadline=0 WHERE id='a'")
        other=FencedQueue(self.path)
        try:
            self.assertIsNone(other.claim('w2')); self.assertFalse(other.finish('a','w',t['fence'],status='SUCCEEDED',receipt='a'*64));self.assertEqual(other.state('a'),('REVIEW_REQUIRED',1));self.assertEqual(other.state('b'),('QUEUED',0))
        finally:other.close()
    def test_stale_fence_and_handoff(self):
        self.q.enqueue('a',{},0);self.q.enqueue('b',{},1);t=self.q.claim('w')
        self.assertFalse(self.q.finish('a','w','bad',status='SUCCEEDED',receipt='a'*64))
        self.assertTrue(self.q.finish('a','w',t['fence'],status='HANDED_OFF',receipt='b'*64));self.assertEqual(self.q.state('a'),('HANDED_OFF',1));self.assertIsNone(self.q.claim('w2'))
    def test_failure_no_retry(self):
        self.q.enqueue('a',{},0);t=self.q.claim('w');self.assertTrue(self.q.finish('a','w',t['fence'],status='DEAD_LETTER',failure='E_DRIFT'));self.assertIsNone(self.q.claim('w'));self.assertEqual(recovery_advice('E_DRIFT'),'REQUEST_VERIFIED_CONTEXT')
    def test_no_legacy_database(self):
        p=Path(self.tmp.name)/'legacy.db';c=sqlite3.connect(p);c.execute('CREATE TABLE agent_tasks(id TEXT)');c.close()
        with self.assertRaises(ValueError):FencedQueue(p)
    def test_manifest(self):
        root=Path(self.tmp.name);(root/'a.py').write_bytes(b'abc')
        def check(entries):
            b=json.dumps({'artifact_manifest':entries}).encode(); return verify_manifest(b,hashlib.sha256(b).hexdigest(),root)
        entry={'file':'a.py','bytes':3,'sha256':hashlib.sha256(b'abc').hexdigest()};self.assertTrue(check([entry])['all_valid']);(root/'a.py').write_bytes(b'xyz');self.assertFalse(check([entry])['all_valid'])
        # Fail-closed contract: malformed/traversal/duplicate entries return
        # all_valid=False with MALFORMED instead of raising.
        out=check([{**entry,'file':'../a.py'}]);self.assertFalse(out['all_valid']);self.assertEqual(out['files'][0][1],'MALFORMED')
        out=check([entry,entry]);self.assertFalse(out['all_valid']);self.assertEqual(out['files'][1][1],'MALFORMED')
        with self.assertRaises(ValueError):verify_manifest(b'{}','0'*64,root)
        (root/'link.py').symlink_to(root/'a.py');self.assertFalse(check([{**entry,'file':'link.py'}])['all_valid'])
    def test_invalid_task(self):
        with self.assertRaises(ValueError):self.q.enqueue('../x',{},0)
        with self.assertRaises(ValueError):self.q.claim('w',float('nan'))
if __name__=='__main__':unittest.main()
