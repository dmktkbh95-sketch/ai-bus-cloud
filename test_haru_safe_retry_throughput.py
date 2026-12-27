"""Offline throughput regression: real durable queue, simulated clock and executor."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from durable_task_queue import DurableQueue
from durable_worker_adapter import run_once, SafeRetry
from haru_mac_development import run_continuously
from haru_tick_backoff import known_task_outcome


class Clock:
    def __init__(self, limit):
        self.now = 100
        self.limit = limit
        self.waits = []

    def is_set(self):
        return len(self.waits) >= self.limit

    def wait(self, delay):
        self.waits.append(delay)
        self.now += delay


class SafeRetryThroughputTests(unittest.TestCase):
    def test_unrelated_task_starts_after_one_second_not_thirty(self):
        with tempfile.TemporaryDirectory() as root:
            queue = DurableQueue(Path(root) / "tasks.db")
            tasks = [{"id": "A", "state": "candidate", "paths": ["personal-agent/server/a.py"]},
                     {"id": "B", "state": "candidate", "paths": ["personal-agent/server/b.py"]}]
            queue.admit(tasks, {"A", "B"}, set())
            clock = Clock(3)
            starts = []
            def execute(tid, token):
                starts.append((tid, clock.now))
                if tid == "A":
                    raise SafeRetry("fixture")
                return {"fixture": True}
            def tick():
                return run_once(queue, "worker", lambda: clock.now, execute,
                                lambda *args: True, require_review=True,
                                approved_tasks=tasks, allow_unrelated_review=True)
            emitted = []
            run_continuously(tick, clock, emitted.append)
            self.assertEqual(starts, [("A", 100), ("B", 101)])
            self.assertEqual(clock.waits, [1, 1, 30])
            self.assertEqual(emitted[0]["state"], "safe_retry")
            self.assertEqual(emitted[1]["state"], "awaiting_review")
            self.assertEqual(queue.completed_ids(), set())

    def test_unknown_effect_and_idle_are_not_fast_tracked(self):
        clock = Clock(4)
        results = iter([{"state": "review_required", "task_id": "A"},
                        {"state": "stale_lease", "task_id": "B"},
                        {"state": "idle"},
                        {"state": "safe_retry"}])
        run_continuously(lambda: next(results), clock, lambda row: None)
        self.assertEqual(clock.waits, [30, 30, 30, 30])

    def test_parallel_safe_failure_advances_without_counting_completion(self):
        clock = Clock(1)
        run_continuously(lambda: {"state": "parallel_tick",
                                 "authors": [{"state": "failed", "task_id": "A"},
                                             {"state": "idle"}]},
                         clock, lambda row: None)
        self.assertEqual(clock.waits, [1])
        self.assertFalse(known_task_outcome({"state": "review_required", "task_id": "A"}))

    def test_no_disjoint_task_still_waits_for_queue_deadline(self):
        with tempfile.TemporaryDirectory() as root:
            queue = DurableQueue(Path(root) / "tasks.db")
            task = {"id": "A", "state": "candidate", "paths": ["personal-agent/server/a.py"]}
            queue.admit([task], {"A"}, set())
            clock = Clock(3)
            starts = []
            def execute(tid, token):
                starts.append(clock.now)
                raise SafeRetry("fixture")
            def tick():
                return run_once(queue, "worker", lambda: clock.now, execute,
                                lambda *args: True, require_review=True,
                                approved_tasks=[task], allow_unrelated_review=True)
            run_continuously(tick, clock, lambda row: None)
            self.assertEqual(starts, [100, 131])
            self.assertEqual(clock.waits, [1, 30, 1])

if __name__ == "__main__":
    unittest.main()
