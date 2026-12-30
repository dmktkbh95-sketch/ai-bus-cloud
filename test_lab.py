import os
import tempfile
import time
import unittest
from pathlib import Path
from lab import JobStore, Worker, MockAdapter, Conflict, AuthError, validate_config
class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=JobStore(Path(self.temp.name)/"jobs.db")
    def tearDown(self): self.temp.cleanup()
    def test_dedup_and_mismatch(self):
        a=self.store.submit("req-1","hello","simple")
        b=self.store.submit("req-1","hello","simple")
        self.assertEqual(a["job_id"],b["job_id"])
        with self.assertRaises(Conflict): self.store.submit("req-1","changed","simple")
    def test_invalid_input(self):
        with self.assertRaises(ValueError): self.store.submit("","hello","simple")
        with self.assertRaises(ValueError): self.store.submit("req-2","hello","other")
        with self.assertRaises(ValueError): self.store.submit("req-3","x"*4001,"simple")
    def test_roles_and_hash(self):
        a=self.store.submit("multi-1","Review two brands","complex")
        w=Worker(self.store,MockAdapter())
        w.step()
        done=self.store.get(a["job_id"])
        self.assertEqual(done["status"],"DONE")
        self.assertEqual([r["role"] for r in done["result"]["roles"]],["research","verify","synthesize"])
        self.assertTrue(all(r["mode"]=="MOCK" for r in done["result"]["roles"]))
        self.assertEqual(len(done["result_digest"]),64)
        self.assertEqual(done["execution_id"],done["result"]["execution_id"])
    def test_cancel_and_restart(self):
        a=self.store.submit("cancel-1","hello","simple")
        self.store.cancel(a["job_id"])
        self.assertEqual(self.store.get(a["job_id"])["status"],"CANCELED")
        b=self.store.submit("restart-1","hello","simple")
        self.store.claim()
        other=JobStore(Path(self.temp.name)/"jobs.db")
        other.recover()
        self.assertEqual(other.get(b["job_id"])["status"],"FAILED")
    def test_retry_limit_and_timeout(self):
        class Fail:
            def run(self,*args): raise TimeoutError("ignored")
        a=self.store.submit("fail-1","hello","simple")
        w=Worker(self.store,Fail(),max_attempts=2)
        w.step(); self.assertEqual(self.store.get(a["job_id"])["status"],"QUEUED")
        w.step(); self.assertEqual(self.store.get(a["job_id"])["status"],"FAILED")
        self.assertEqual(self.store.get(a["job_id"])["attempts"],2)
        self.assertNotIn("ignored",str(self.store.get(a["job_id"])))
    def test_late_completion_after_cancel_denied(self):
        a=self.store.submit("late-1","hello","simple")
        execution=self.store.claim()
        self.store.cancel(a["job_id"])
        self.assertFalse(self.store.finish(a["job_id"],execution["execution_id"],{"fake":"late"}))
        self.assertEqual(self.store.get(a["job_id"])["status"],"CANCELED")
        self.assertIsNone(self.store.get(a["job_id"])["result_digest"])
    def test_restart_status_reconnect(self):
        a=self.store.submit("persist-1","hello","simple")
        Worker(self.store,MockAdapter()).step()
        other=JobStore(Path(self.temp.name)/"jobs.db")
        self.assertEqual(other.get(a["job_id"])["result_digest"],self.store.get(a["job_id"])["result_digest"])
    def test_validate_no_remote(self):
        with self.assertRaises(ValueError): validate_config("https://example.org/work")
        validate_config("http://127.0.0.1:5678/webhook/haru-lab")
if __name__=="__main__": unittest.main()
