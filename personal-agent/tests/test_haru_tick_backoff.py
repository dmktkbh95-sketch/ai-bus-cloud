import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from haru_tick_backoff import TickBackoff

class TickBackoffTest(unittest.TestCase):
    def test_bounded_and_reset(self):
        p = TickBackoff()
        self.assertEqual([p.delay("blocked") for _ in range(4)], [5,10,20,40])
        for _ in range(20):
            self.assertLessEqual(p.delay("blocked"), 300)
        self.assertEqual(p.delay("awaiting_review"), 5)
        self.assertEqual(p.delay("blocked"), 5)
        self.assertEqual(p.delay("idle"), 30)

    def test_known_safe_outcome_advances_other_work(self):
        p = TickBackoff()
        self.assertEqual(p.delay("blocked"), 5)
        for state in ("safe_retry", "failed"):
            self.assertEqual(p.delay_for_result({"state": state, "task_id": "A"}), 5)
            self.assertEqual(p.failures, 0)
        self.assertEqual(p.delay("blocked"), 5)

    def test_unknown_effect_or_missing_identity_never_fast_tracked(self):
        p = TickBackoff()
        for row in ({"state": "safe_retry"}, {"state": "failed", "task_id": ""},
                    {"state": "stale_lease", "task_id": "A"},
                    {"state": "review_required", "task_id": "A"},
                    {"state": "idle"}):
            self.assertEqual(p.delay_for_result(row), 30)

    def test_malformed_results_use_blocked_backoff(self):
        p = TickBackoff()
        for row, seconds in ((None, 5), ([], 10), ({"state": False}, 20)):
            self.assertEqual(p.delay_for_result(row), seconds)

    def test_real_queue_safe_retry_preserves_own_deadline(self):
        import tempfile
        from durable_task_queue import DurableQueue
        from durable_worker_adapter import SafeRetry, run_once
        with tempfile.TemporaryDirectory() as root:
            q = DurableQueue(Path(root) / "queue.db")
            tasks = [{"id": i, "state": "candidate", "paths": [i + ".py"]}
                     for i in ("A", "B")]
            q.admit(tasks, {"A", "B"}, set())
            starts = []
            def tick(now):
                def execute(tid, token):
                    starts.append((tid, token, now))
                    if tid == "A":
                        raise SafeRetry("fixture")
                    return {"fixture": True}
                return run_once(q, "worker", lambda: now, execute,
                                lambda *_: True, approved_tasks=tasks,
                                require_review=True, allow_unrelated_review=True)
            p = TickBackoff()
            first = tick(100)
            self.assertEqual(first["state"], "safe_retry")
            second = tick(100 + p.delay_for_result(first))
            self.assertEqual(second["state"], "awaiting_review")
            self.assertEqual(starts, [("A", 1, 100), ("B", 1, 105)])
            self.assertIsNone(q.claim("other", 129, approved_tasks=[tasks[0]],
                                     require_review=True, allow_unrelated_review=True))
            self.assertEqual(q.claim("other", 130, approved_tasks=[tasks[0]],
                                     require_review=True, allow_unrelated_review=True), ("A", 2))
