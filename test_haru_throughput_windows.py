"""Offline evidence and equal-window throughput regression tests."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from durable_task_queue import DurableQueue
from haru_throughput_windows import measure


class ThroughputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "queue.db"
        DurableQueue(self.path)

    def add(self, tid, stamp, *, token=1, review_token=1, reviewer="reviewer",
            state="completed"):
        sha = "a"*40
        url = "https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/1"
        receipt = {"task_id": tid, "lease_token": token, "commit_sha": sha,
                   "pr_url": url, "author": "author", "model": {"model": "author"}}
        review = {"lease_token": review_token, "commit_sha": sha, "pr_url": url,
                  "approved": True, "reviewer": reviewer, "evidence": "fixture"}
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO tasks(id,state,token,receipt) VALUES(?,?,?,?)",
                       (tid,state,token,json.dumps(receipt)))
            db.execute("INSERT INTO development_completions VALUES(?,?)",(tid,stamp))
            db.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'independent_review',?)",
                       (tid,json.dumps(review)))

    def report(self):
        return measure(self.path, baseline_end=3600, current_end=7200)

    def test_fivefold_observed_not_causal(self):
        self.add("base",3600)
        for i in range(5):
            self.add("current"+str(i),3601+i)
        r=self.report()
        self.assertEqual(r["observed_count_ratio"],5)
        self.assertTrue(r["fivefold_observed_count"])
        self.assertFalse(r["causal_speedup_verified"])
        self.assertFalse(r["merge_or_deploy_verified"])

    def test_boundaries_and_zero_current(self):
        self.add("outside",0)
        self.add("base",3600)
        self.add("future",7201)
        r=self.report()
        self.assertEqual(r["baseline"]["recorded_reviewed"],1)
        self.assertEqual(r["current"]["recorded_reviewed"],0)
        self.assertEqual(r["observed_count_ratio"],0)

    def test_zero_baseline_unknown(self):
        self.add("current",7200)
        r=self.report()
        self.assertIsNone(r["observed_count_ratio"])
        self.assertIsNone(r["fivefold_observed_count"])

    def test_bad_lease_or_self_review_invalidates_ratio(self):
        self.add("base",1)
        self.add("badtoken",3601,review_token=2)
        self.add("selfreview",3602,reviewer="AUTHOR")
        r=self.report()
        self.assertEqual(r["current"]["invalid_evidence"],2)
        self.assertIsNone(r["observed_count_ratio"])

    def test_orphan_and_noncompleted_records_not_counted(self):
        self.add("base",1)
        self.add("pending",3601,state="awaiting_review")
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO development_completions VALUES('orphan',3602)")
        self.assertEqual(self.report()["current"]["invalid_evidence"],2)

    def test_latest_review_not_old_approval(self):
        self.add("base",1)
        self.add("current",3601)
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO events(task_id,kind,detail) VALUES('current','independent_review','{}')")
        self.assertEqual(self.report()["current"]["invalid_evidence"],1)

    def test_invalid_timestamp_blocks_ratio(self):
        self.add("base",1)
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO development_completions VALUES('bad','invalid')")
        self.assertEqual(self.report()["ratio_status"],"invalid_evidence")

    def test_missing_db_and_overlapping_windows(self):
        with self.assertRaises(FileNotFoundError):
            measure(self.path.parent/"missing.db",baseline_end=3600,current_end=7200)
        self.assertFalse((self.path.parent/"missing.db").exists())
        with self.assertRaises(ValueError):
            measure(self.path,baseline_end=3600,current_end=7100)


if __name__ == "__main__":
    unittest.main()
