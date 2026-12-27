import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("probe", BASE / "queue_probe.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
NOW = 1796639999

class TestProbe(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "queue.db"

    def make(self, times=False):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE dev_mailbox (cycle TEXT, task TEXT, state TEXT, lease_until INTEGER, result_digest TEXT" +
                       (", started_at INTEGER, finished_at INTEGER)" if times else ")"))

    def test_empty(self):
        self.make()
        o=m.probe(self.db,NOW)
        self.assertEqual((o["probe_status"],o["pending"],o["running"]),("mailbox_counts",0,0))
        self.assertEqual(o["time_status"],"not_recorded_in_mailbox_schema")

    def test_counts_and_no_changes_or_task_output(self):
        self.make()
        with sqlite3.connect(self.db) as db:
            db.executemany("INSERT INTO dev_mailbox VALUES ('c','private task',?,?,'private digest')",
                           [("queued",None),("leased",NOW+30),("leased",NOW),("submitted",None),("review_required",None)])
        before=hashlib.sha256(self.db.read_bytes()).digest()
        o=m.probe(self.db,NOW)
        self.assertEqual((o["pending"],o["running"]),(1,1))
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).digest(),before)
        self.assertNotIn("private",json.dumps(o))

    def test_malformed_active_lease_is_not_reported_as_zero(self):
        for malformed in (None, "not-a-timestamp", 1.25):
            with self.subTest(malformed=malformed):
                self.make()
                try:
                    with sqlite3.connect(self.db) as db:
                        db.execute("INSERT INTO dev_mailbox VALUES ('c','t','leased',?,NULL)",
                                   (malformed,))
                    o = m.probe(self.db, NOW)
                    self.assertEqual((o["probe_status"], o["pending"], o["running"]),
                                     ("unavailable", None, None))
                finally:
                    self.db.unlink()

    def test_wal_excludes_uncommitted_rows_and_expired_leases(self):
        self.make()
        db = sqlite3.connect(self.db)
        try:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            db.execute("INSERT INTO dev_mailbox VALUES ('c','dummy','queued',NULL,NULL)")
            db.commit()
            db.executemany("INSERT INTO dev_mailbox VALUES ('c','dummy','leased',?,NULL)",
                           [(NOW + 30,), (NOW,)])
            before = m.probe(self.db, NOW)
            self.assertEqual((before["probe_status"], before["pending"], before["running"]),
                             ("mailbox_counts", 1, 0))
            db.commit()
            after = m.probe(self.db, NOW)
            self.assertEqual((after["probe_status"], after["pending"], after["running"]),
                             ("mailbox_counts", 1, 1))
        finally:
            db.close()

    def test_missing_never_creates_database(self):
        self.assertEqual(m.probe(self.db,NOW)["probe_status"],"unavailable")
        self.assertFalse(self.db.exists())

    def test_symlink_rejected(self):
        self.make()
        link=self.db.with_name("alias")
        link.symlink_to(self.db)
        self.assertIsNone(m.probe(link,NOW)["pending"])

    def test_view_rejected(self):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE VIEW dev_mailbox AS SELECT 1")
        self.assertIsNone(m.probe(self.db,NOW)["pending"])

    def test_unknown_state_is_not_zero(self):
        self.make()
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO dev_mailbox VALUES ('c','t','invented',NULL,NULL)")
        self.assertIsNone(m.probe(self.db,NOW)["pending"])

    def test_submission_does_not_prove_completion(self):
        self.make(times=True)
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO dev_mailbox VALUES ('c','t','submitted',NULL,'r',?,?)",(NOW-2,NOW-1))
        o=m.probe(self.db,NOW)
        self.assertEqual(o["last_started_at"],NOW-2)
        self.assertIsNone(o["last_completed_at"])
        self.assertEqual(o["time_status"],"mailbox_submission_only")

    def test_output_validator_accepts_probe_and_rejects_unexpected(self):
        self.make()
        def validate(raw):
            return subprocess.run(["python3", "-B", str(BASE/"validate_output.py")],
                                  input=json.dumps(raw), text=True, capture_output=True)
        good=m.probe(self.db,NOW)
        self.assertEqual(validate(good).returncode,0)
        for change in ({"pending":True},{"secret":"private"},
                       {"last_completed_at":NOW}, {"probe_status":"unavailable"}):
            r=validate({**good,**change})
            self.assertNotEqual(r.returncode,0)
            self.assertEqual(r.stdout,"")
            self.assertNotIn("private",r.stderr)

    def test_embedded_payload_matches_auditable_source(self):
        d=json.loads((BASE/"ssm-document-v2.json").read_text())
        lines=d["mainSteps"][0]["inputs"]["runCommand"]
        payload=lines[2:-1]
        self.assertEqual("\n".join(payload)+"\n",(BASE/"queue_probe.py").read_text())
        shell=subprocess.run(["bash","-n"],input="\n".join(lines)+"\n",text=True,capture_output=True)
        self.assertEqual(shell.returncode,0,shell.stderr)

if __name__=="__main__":
    unittest.main()
