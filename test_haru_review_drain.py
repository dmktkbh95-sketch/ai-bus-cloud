"""Offline review-lane regression: bounded drain and malformed receipt isolation."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from durable_task_queue import DurableQueue
from haru_dev_service import DevelopmentService


class ReviewDrainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue = DurableQueue(Path(tmp.name) / "queue.db")
        self.service = DevelopmentService(self.queue, None, Path(tmp.name))

    def add(self, tid, raw=None, due=0):
        with sqlite3.connect(self.queue.path) as db:
            db.execute("INSERT INTO tasks(id,state,receipt,review_after) VALUES(?,?,?,?)",
                       (tid, "awaiting_review", raw if raw is not None else
                        json.dumps({"fixture": True}), due))

    def state(self, tid):
        with sqlite3.connect(self.queue.path) as db:
            return db.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()[0]

    def test_malformed_head_is_quarantined_and_next_review_runs(self):
        self.add("bad", "{not-json")
        self.add("good")
        self.assertEqual(self.queue.pending_review(now=100), ("bad", None))
        def review(tid, receipt):
            self.assertEqual(tid, "good")
            self.assertEqual(receipt, {"fixture": True})
            self.queue.block_review(tid, "fixture")
        with patch("haru_dev_service.time.time", return_value=100), patch.object(
                self.service, "_review_pending", side_effect=review) as checked:
            self.assertEqual(self.service.drain_reviews(), {"handled": 2})
            self.assertEqual(checked.call_count, 1)
        self.assertEqual(self.state("bad"), "review_required")
        self.assertEqual(self.state("good"), "review_required")
        self.assertEqual(self.queue.completed_ids(), set())

    def test_excessive_nesting_does_not_starve_later_review(self):
        self.add("deep", "[" * 10000 + "0" + "]" * 10000)
        self.add("next")
        with patch("haru_dev_service.time.time", return_value=100), patch.object(
                self.service, "_review_pending",
                side_effect=lambda tid, _: self.queue.defer_review(tid, 100, "fixture")) as checked:
            self.assertEqual(self.service.drain_reviews(), {"handled": 2})
            checked.assert_called_once_with("next", {"fixture": True})
        self.assertEqual(self.state("deep"), "review_required")
        self.assertEqual(self.state("next"), "awaiting_review")
        self.assertIsNone(self.queue.pending_review(now=100))
        self.assertEqual(self.queue.completed_ids(), set())

    def test_limit_and_deferred_task(self):
        self.add("deferred", due=200)
        for i in range(5):
            self.add(str(i))
        def review(tid, receipt):
            self.queue.block_review(tid, "fixture")
        with patch("haru_dev_service.time.time", return_value=100), patch.object(
                self.service, "_review_pending", side_effect=review) as checked:
            self.assertEqual(self.service.drain_reviews(), {"handled": 3})
            self.assertEqual([c.args[0] for c in checked.call_args_list], ["0", "1", "2"])
            self.assertEqual(self.service.drain_reviews(), {"handled": 2})
            self.assertEqual(self.service.drain_reviews(), {"handled": 0})
        self.assertEqual(self.state("deferred"), "awaiting_review")

    def test_transient_failure_does_not_starve_later_review(self):
        self.add("first")
        self.add("second")
        def review(tid, receipt):
            if tid == "first":
                raise OSError("fixture")
            self.queue.block_review(tid, "fixture")
        with patch("haru_dev_service.time.time", return_value=100), patch.object(
                self.service, "_review_pending", side_effect=review) as checked:
            self.assertEqual(self.service.drain_reviews(), {"handled": 2})
            self.assertEqual(checked.call_count, 2)
        self.assertEqual(self.state("first"), "awaiting_review")
        self.assertIsNone(self.queue.pending_review(now=100))
        self.assertEqual(self.queue.pending_review(now=220)[0], "first")

    def test_unchanged_pending_row_never_replayed_within_drain(self):
        self.add("first")
        with patch.object(self.service, "_review_pending") as checked:
            self.assertEqual(self.service.drain_reviews(), {"handled": 1})
            self.assertEqual(checked.call_count, 1)

    def test_limit_strict_and_single_tick_compatibility(self):
        for n in (True, 0, 4, 1.0):
            with self.subTest(n=n), self.assertRaises(ValueError):
                self.service.drain_reviews(limit=n)
        self.add("first")
        self.add("second")
        with patch.object(self.service, "_review_pending",
                          side_effect=lambda tid, _: self.queue.block_review(tid, "fixture")):
            self.service.review_tick()
        self.assertEqual(self.queue.pending_review()[0], "second")


if __name__ == "__main__":
    unittest.main()
