import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1] / "server"
sys.path.insert(0, str(SERVER))
import jobs

class Clock(datetime):
    current = datetime(2026, 12, 28, 0, 0, tzinfo=timezone.utc)
    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)

class ApprovalConsumptionExpiry(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.con = sqlite3.connect(Path(area.name) / "fixture.db")
        self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        self.con.executescript((SERVER / "schema.sql").read_text())
        Clock.current = datetime(2026, 12, 28, tzinfo=timezone.utc)
        with patch.object(jobs, "datetime", Clock), patch.object(jobs, "approval_ttl_sec", return_value=.1):
            with self.con:
                self.job, _ = jobs.create(self.con, message="합성 업무")
                _, self.token, self.digest = jobs.approve(self.con, self.job["id"], self.job["actionHash"])

    def read(self):
        return self.con.execute("SELECT state, approval_token, approval_consumed_at, attempt FROM jobs WHERE id=?", (self.job["id"],)).fetchone()

    def consume_at(self, delay_ms):
        original = jobs.action_hash
        def slow_hash(row):
            value = original(row)
            Clock.current += timedelta(milliseconds=delay_ms)
            return value
        with patch.object(jobs, "datetime", Clock), patch.object(jobs, "action_hash", side_effect=slow_hash):
            with self.con:
                return jobs.run(self.con, self.job["id"], self.token, self.digest)
    
    def test_expiry_during_hashing_is_rejected(self):
        with self.assertRaises(jobs.JobError) as raised:
            self.consume_at(200)
        self.assertEqual(raised.exception.code, "approval_expired")
        row = self.read()
        self.assertEqual(row["state"], "pending_approval")
        self.assertIsNone(row["approval_token"])
        self.assertIsNone(row["approval_consumed_at"])
        self.assertEqual(row["attempt"] or 0, 0)

    def test_consumption_exactly_at_expiry_is_rejected(self):
        with self.assertRaises(jobs.JobError) as raised:
            self.consume_at(100)
        self.assertEqual(raised.exception.code, "approval_expired")

    def test_valid_consumption_and_replay(self):
        self.consume_at(50)
        row = self.read()
        self.assertEqual(row["state"], "running")
        self.assertIsNone(row["approval_token"])
        with self.assertRaises(jobs.JobError):
            self.consume_at(0)
