"""Offline regressions of the existing DurableQueue; no external calls."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from durable_task_queue import DurableQueue


class QueueLeaseAndRetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "queue.db"
        self.q = DurableQueue(self.path)

    def admit(self, rows):
        tasks = [{"id": k, "state": "candidate", "paths": [v]} for k, v in rows]
        return self.q.admit(tasks, {x["id"] for x in tasks}, set())

    def test_same_worker_cannot_claim_two_leases_across_connections(self):
        self.admit([("a", "a.py"), ("b", "b.py")])
        other = DurableQueue(self.path)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda q: q.claim("same-worker", 100), [self.q, other]))
        self.assertEqual(sum(x is not None for x in results), 1)
        self.assertIsNotNone(self.q.claim("other-worker", 101))

    def test_case_and_unicode_aliases_hold_same_scope(self):
        self.admit([("a", "src/Café.py"), ("b", "src/CAFE\u0301.py"), ("c", "src/other.py")])
        self.assertEqual(self.q.claim("w1", 100), ("a", 1))
        self.assertEqual(self.q.claim("w2", 100), ("c", 1))

    def test_delayed_retry_preserves_alias_scope(self):
        self.admit([("a", "X.py"), ("b", "x.py"), ("c", "other.py")])
        self.q.claim("w1", 100)
        self.q.fail("a", "w1", 1, 101, "preflight", retryable=True, retry_delay=30)
        self.assertEqual(self.q.claim("w2", 102), ("c", 1))

    def test_ambiguous_publication_never_automatically_retries(self):
        self.admit([("a", "a.py"), ("b", "a.py"), ("c", "c.py")])
        opt = {"require_review": True, "allow_unrelated_review": True}
        self.assertEqual(self.q.claim("w1", 100, **opt), ("a", 1))
        self.assertTrue(self.q.mark_publication_scope("a", "w1", 1, 101, "haru/dev-a-1"))
        state = self.q.fail("a", "w1", 1, 102, "network", retryable=True, return_state=True)
        self.assertEqual(state, "review_required")
        self.assertEqual(DurableQueue(self.path).claim("w2", 103, **opt), ("c", 1))
        with sqlite3.connect(self.path) as c:
            self.assertEqual(c.execute("SELECT publication_ref FROM tasks WHERE id='a'").fetchone()[0], "haru/dev-a-1")

    def test_invalid_paths_rejected(self):
        for p in ("../bad.py", "a\\b.py", "C:bad.py", "a\x00.py", "a//b.py"):
            with self.subTest(p=p), self.assertRaises(ValueError):
                self.admit([("bad", p)])

    def test_nonfinite_leases_rejected(self):
        self.admit([("a", "a.py")])
        for ttl in (True, float("nan"), float("inf"), 0):
            with self.assertRaises(ValueError):
                self.q.claim("w", 100, ttl=ttl)
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        with self.assertRaises(ValueError):
            self.q.heartbeat("a", "w", 1, 101, ttl=float("inf"))
        self.assertTrue(self.q.lease_is_current("a", "w", 1, 101))

    def test_approved_capacity_ignores_revoked_ready_rows(self):
        self.admit([("a", "a.py"), ("b", "b.py")])
        c = {"id": "c", "state": "candidate", "paths": ["c.py"]}
        self.assertEqual(self.q.admit([c], {"c"}, set(), limit=1,
                                      count_only_approved=True), ["c"])
        self.assertEqual(self.q.claim("w", 100, approved_tasks=[c]), ("c", 1))


if __name__ == "__main__":
    unittest.main()
