"""Offline review-lane orchestration: real SQLite queue, mocked reviewer."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace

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

    def test_review_only_tick_releases_completed_receipt_without_author_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            policy = state / "development-policy.json"
            policy.touch()
            approvals = state / "approvals.json"
            approvals.touch()
            catalog = state / "catalog.json"
            q = DurableQueue(state / "tasks.db")
            q.admit([{"id": "T0", "state": "candidate", "paths": ["file.py"]}],
                    {"T0"}, set())
            tid, token = q.claim("author", 100)
            self.assertTrue(q.finish(tid, "author", token, 101, {
                "commit_sha": "a"*40, "publication": "local_only",
                "model": {"model": "author"}}))
            runtime = SimpleNamespace(inventory=lambda: {"reviewer"}, generate=Mock())
            roster = mac.MacModelRoster(("author",), "reviewer")

            def review(queue, scheduler, repo, base, *, pending):
                self.assertEqual(scheduler.available_author_models, ())
                self.assertEqual(scheduler.author_models, ("author",))
                self.assertTrue(queue.review_local(pending[0], True, "fixture",
                    commit_sha=pending[1]["commit_sha"], reviewer="reviewer"))
                return {"task_id": pending[0], "approved": True,
                        "integration_sha": "b"*40}

            with patch.object(mac, "refresh", return_value=(catalog, approvals, {})), \
                 patch.object(mac, "available_memory_bytes", return_value=8*1024**3), \
                 patch.object(mac, "resource_block", return_value=None), \
                 patch.object(mac, "run_approved_code_task") as author, \
                 patch.object(mac, "review_tick", side_effect=review) as reviewer:
                result = mac.tick(state, state, catalog, approvals, "haru/fixture",
                                  runtime=runtime, roster=roster)
                self.assertEqual(result["state"], "idle")
                self.assertEqual(result["idle_reason"], "ollama_author_missing")
                self.assertEqual(result["author_slots"], 0)
                self.assertEqual(result["review_integrated"], 1)
                self.assertTrue(mac._tick_progress(result))
                self.assertEqual(q.completed_ids(), {"T0"})
                self.assertIsNone(q.pending_review())
                reviewer.assert_called_once()
                author.assert_not_called()
                runtime.generate.assert_not_called()

    def test_review_only_tick_respects_busy_lane_and_missing_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            approvals = state / "approvals.json"
            approvals.touch()
            catalog = state / "catalog.json"
            runtime = SimpleNamespace(inventory=lambda: {"reviewer"}, generate=Mock())
            roster = mac.MacModelRoster(("author",), "reviewer")
            with patch.object(mac, "available_memory_bytes", return_value=8*1024**3), \
                 patch.object(mac, "resource_block", return_value=None), \
                 patch.object(mac, "run_approved_code_task") as author, \
                 patch.object(mac, "drain_reviews") as drain:
                result = mac.tick(state, state, catalog, approvals, "haru/fixture",
                                  runtime=runtime, roster=roster)
                self.assertEqual(result["idle_reason"], "ollama_author_missing")
                (state / "development-policy.json").touch()
                lane = Mock(busy=True)
                with patch.object(mac, "refresh", return_value=(catalog, approvals, {})):
                    result = mac.tick(state, state, catalog, approvals, "haru/fixture",
                                      runtime=runtime, roster=roster, review_lane=lane)
                self.assertEqual(result["state"], "review_wait")
                lane.submit.assert_not_called()
                drain.assert_not_called()
                author.assert_not_called()
                runtime.generate.assert_not_called()

    def test_missing_reviewer_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = SimpleNamespace(inventory=lambda: {"author"}, generate=Mock())
            roster = mac.MacModelRoster(("author",), "reviewer")
            with self.assertRaisesRegex(RuntimeError, "ollama_reviewer_missing"):
                mac.prepare_scheduler(Path(tmp) / "model-calls.db", roster, runtime)
            runtime.generate.assert_not_called()

    def test_invalid_limit_refused_before_read(self):
        from unittest.mock import Mock
        q = Mock()
        for invalid in (0, 4, True):
            with self.assertRaises(ValueError):
                mac.drain_reviews(q, None, None, "haru/fixture", limit=invalid)
        q.pending_review.assert_not_called()


if __name__ == "__main__":
    unittest.main()
