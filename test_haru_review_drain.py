"""Offline review-lane orchestration: real SQLite queue, mocked reviewer."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
import haru_mac_development as mac
from durable_task_queue import DurableQueue


class ReviewDrainTests(unittest.TestCase):
    def test_drains_three_due_receipts_serially_then_preserves_fourth(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = DurableQueue(Path(tmp) / "tasks.db")
            tasks = [{"id": "T" + str(i), "state": "candidate",
                      "paths": ["file" + str(i) + ".py"]} for i in range(4)]
            q.admit(tasks, {t["id"] for t in tasks}, set())
            for task in tasks:
                tid, token = q.claim("author", 100)
                self.assertEqual(tid, task["id"])
                self.assertTrue(q.finish(tid, "author", token, 101, {
                    "commit_sha": "a"*40, "publication": "local_only",
                    "model": {"model": "author"}}))
            def review(queue, scheduler, repo, base, *, pending):
                tid, receipt = pending
                self.assertTrue(queue.review_local(tid, True, "fixture",
                    commit_sha=receipt["commit_sha"], reviewer="reviewer"))
                return {"task_id": tid, "approved": True, "integration_sha": "b"*40}
            with patch.object(mac, "review_tick", side_effect=review) as run:
                rows, metrics = mac.drain_reviews(q, None, None, "haru/fixture")
                self.assertEqual(run.call_count, 3)
                self.assertEqual([r["task_id"] for r in rows], ["T0", "T1", "T2"])
                self.assertEqual(metrics["review_integrated"], 3)
                self.assertEqual(q.pending_review()[0], "T3")
                rows, metrics = mac.drain_reviews(q, None, None, "haru/fixture")
                self.assertEqual([r["task_id"] for r in rows], ["T3"])
                self.assertEqual(metrics["review_attempts"], 1)

    def test_deferral_does_not_retry_same_receipt_in_batch(self):
        from unittest.mock import Mock
        q = Mock()
        q.pending_review.return_value = ("T0", {})
        with patch.object(mac, "review_tick", return_value={
                "task_id": "T0", "state": "review_deferred"}) as run:
            rows, metrics = mac.drain_reviews(q, None, None, "haru/fixture")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(metrics["review_integrated"], 0)
        self.assertFalse(mac._tick_progress({"state": "idle", "reviews": rows}))

    def test_success_before_later_deferral_remains_progress(self):
        self.assertTrue(mac._tick_progress({"state": "idle",
            "review": {"state": "review_deferred"},
            "reviews": [{"approved": True, "integration_sha": "a"*40},
                        {"state": "review_deferred"}]}))

    def test_invalid_limit_refused_before_read(self):
        from unittest.mock import Mock
        q = Mock()
        for invalid in (0, 4, True):
            with self.assertRaises(ValueError):
                mac.drain_reviews(q, None, None, "haru/fixture", limit=invalid)
        q.pending_review.assert_not_called()


if __name__ == "__main__":
    unittest.main()
