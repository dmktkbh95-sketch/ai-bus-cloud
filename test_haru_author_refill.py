"""Offline bounded author refill while a single review lane is still busy."""
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from durable_task_queue import DurableQueue
from haru_mac_development import author_lane, review_backlog_has_room


class AuthorRefillTests(unittest.TestCase):
    def test_author_refills_before_review_finishes_using_real_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = DurableQueue(Path(tmp) / "tasks.db")
            tasks = [{"id": "T" + str(i), "state": "candidate",
                      "paths": ["file" + str(i) + ".py"]} for i in range(4)]
            queue.admit(tasks, {t["id"] for t in tasks}, set())
            tid, token = queue.claim("first", 100)
            self.assertTrue(queue.finish(tid, "first", token, 101, {"fixture": True}))
            active, release = threading.Event(), threading.Event()
            def review():
                active.set()
                if not release.wait(10):
                    raise RuntimeError("fixture deadline")
            def author(slot):
                self.assertFalse(release.is_set())
                claim = queue.claim("author-" + str(slot), 102,
                                    require_review=True, allow_unrelated_review=True,
                                    independent_author_slots=2, approved_tasks=tasks)
                if claim is None:
                    return {"state": "idle"}
                ident, fence = claim
                self.assertTrue(queue.finish(ident, "author-" + str(slot), fence,
                                             103, {"fixture": True}))
                return {"state": "awaiting_review", "task_id": ident}
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(review)
                try:
                    self.assertTrue(active.wait(5))
                    rows = author_lane(author, 1, review_active=lambda: not future.done(),
                                       can_refill=lambda: review_backlog_has_room(queue))
                    self.assertEqual([r["task_id"] for r in rows], ["T1", "T2", "T3"])
                    self.assertFalse(future.done())
                    self.assertEqual(queue.completed_ids(), set())
                finally:
                    release.set()
                future.result()

    def test_stops_after_review_or_resource_backpressure(self):
        for active, room in ((False, True), (True, False)):
            run = Mock(return_value={"state": "awaiting_review", "task_id": "T0"})
            rows = author_lane(run, 1, review_active=lambda: active,
                               can_refill=lambda: room)
            self.assertEqual(len(rows), 1)
            run.assert_called_once_with(1)

    def test_idle_and_unknown_effect_do_not_refill(self):
        for state in ("idle", "review_required", "stale_lease"):
            run = Mock(return_value={"state": state, "task_id": "T0"})
            author_lane(run, 1, review_active=lambda: True, can_refill=lambda: True)
            run.assert_called_once_with(1)

    def test_refill_is_bounded_and_validated(self):
        run = Mock(return_value={"state": "safe_retry", "task_id": "T0"})
        rows = author_lane(run, 2, review_active=lambda: True, can_refill=lambda: True)
        self.assertEqual(len(rows), 3)
        self.assertEqual(run.call_count, 3)
        with self.assertRaises(ValueError):
            author_lane(run, 1, review_active=lambda: True, can_refill=lambda: True, limit=4)

    def test_review_backpressure_counts_pending_and_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = DurableQueue(Path(tmp) / "tasks.db")
            tasks = [{"id": "T" + str(i), "state": "candidate",
                      "paths": ["file" + str(i) + ".py"]} for i in range(6)]
            queue.admit(tasks, {t["id"] for t in tasks}, set())
            for _ in tasks:
                tid, token = queue.claim("author", 100)
                self.assertTrue(queue.finish(tid, "author", token, 101, {"fixture": True}))
            self.assertFalse(review_backlog_has_room(queue))
            self.assertTrue(review_backlog_has_room(queue, soft_limit=7))


if __name__ == "__main__":
    unittest.main()
