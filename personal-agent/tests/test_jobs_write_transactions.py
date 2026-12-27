import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "server"
sys.path.insert(0, str(SERVER))
import jobs


class JobWriteTransactionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.con = sqlite3.connect(Path(directory.name) / "jobs.db")
        self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript((SERVER / "schema.sql").read_text())

    def test_write_operations_lock_before_reading_the_job(self):
        for operation in ("approve", "cancel", "set_state"):
            with self.subTest(operation=operation):
                with self.con:
                    job, _ = jobs.create(self.con, title="fixture", payload={"message": "fixture"})
                statements = []
                self.con.set_trace_callback(statements.append)
                try:
                    with self.con:
                        if operation == "approve":
                            jobs.approve(self.con, job["id"], job["actionHash"])
                        elif operation == "cancel":
                            jobs.cancel(self.con, job["id"])
                        else:
                            jobs.set_state(self.con, job["id"], "failed")
                finally:
                    self.con.set_trace_callback(None)
                self.assertEqual(statements[0], "BEGIN IMMEDIATE")
                self.assertTrue(statements[1].startswith("SELECT "))

    def test_request_id_is_validated_before_any_write_or_truncation(self):
        prefix='a'*jobs.MAX_REQUEST_ID
        with self.con:
            original,_=jobs.create(self.con,message='fixture',request_id=prefix)
        for invalid in (prefix+'x',prefix+'y',True,17,[],'x'*(jobs.MAX_REQUEST_ID+1)):
            with self.subTest(invalid=type(invalid).__name__):
                with self.assertRaises(jobs.JobError) as error:
                    with self.con:jobs.create(self.con,message='fixture',request_id=invalid)
                self.assertEqual(error.exception.status,400)
        self.assertEqual(len(jobs.list_jobs(self.con)),1)
        with self.con:
            duplicate,created=jobs.create(self.con,message='fixture',request_id=prefix)
        self.assertFalse(created);self.assertEqual(duplicate['id'],original['id'])

    def test_boolean_limit_is_rejected_but_http_string_is_accepted(self):
        for limit in (True, False, float("inf")):
            with self.subTest(limit=limit), self.assertRaises(jobs.JobError) as error:
                jobs.list_jobs(self.con, limit=limit)
            self.assertEqual(error.exception.status, 400)
        self.assertEqual(jobs.list_jobs(self.con, limit="1"), [])


if __name__ == "__main__":
    unittest.main()
