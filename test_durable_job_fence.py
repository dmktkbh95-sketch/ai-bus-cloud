import sqlite3
import tempfile
import unittest
from pathlib import Path
from durable_job_fence import transition

class FenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=str(Path(self.tmp.name)/"jobs.db")
        with sqlite3.connect(self.path) as db:
            db.executescript("""CREATE TABLE durable_jobs(job_id TEXT PRIMARY KEY,user_id TEXT,worker_id TEXT,fencing_token INTEGER,revision INTEGER,status TEXT,stage TEXT,lease_expires_at REAL,cancel_requested_at REAL,updated_at REAL,finished_at REAL);
            CREATE TABLE job_events(job_id TEXT,user_id TEXT,status TEXT,stage TEXT,payload_json TEXT,created_at REAL);
            INSERT INTO durable_jobs VALUES('j','u','w',2,3,'running','claimed',100,NULL,90,NULL);""")
        self.kw=dict(job_id="j",worker_id="w",token=2,revision=3,now=99,status="completed",stage="done")
    def tearDown(self): self.tmp.cleanup()
    def call(self,**kw): return transition(self.path,**dict(self.kw,**kw))
    def test_expired(self): self.assertFalse(self.call(now=100))
    def test_stale_token(self): self.assertFalse(self.call(token=1))
    def test_stale_revision(self): self.assertFalse(self.call(revision=2))
    def test_wrong_worker(self): self.assertFalse(self.call(worker_id="other"))
    def test_terminal_replay(self):
        self.assertTrue(self.call())
        self.assertFalse(self.call())
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM job_events").fetchone()[0],1)
    def test_cancel(self):
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE durable_jobs SET cancel_requested_at=98")
        self.assertFalse(self.call())
        self.assertTrue(self.call(status="unverified",stage="reconcile"))
    def test_event_failure_rolls_back(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TABLE job_events")
        with self.assertRaises(sqlite3.OperationalError): self.call()
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT status FROM durable_jobs").fetchone()[0],"running")
