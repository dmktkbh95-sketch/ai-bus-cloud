import sys
import tempfile
import time
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from durable_task_queue import DurableQueue
import durable_task_queue
from durable_worker_adapter import SafeRetry, run_once
import sqlite3

class DurableQueueTests(unittest.TestCase):
    def test_claim_skips_directory_conflicts_in_both_directions(self):
        for a, b in (("Src/Café", "src/cafe\u0301/x.py"), ("src/a/x.py", "SRC/A")):
            with self.subTest(a=a, b=b), tempfile.TemporaryDirectory() as d:
                q = DurableQueue(Path(d) / "queue.db")
                tasks = [{"id": i, "state": "candidate", "paths": [p]}
                         for i, p in zip("abc", (a, b, "src/another/file.py"))]
                q.admit(tasks, set("abc"), now=100)
                opts = dict(approved_tasks=tasks, require_review=True,
                            allow_unrelated_review=True, independent_author_slots=2)
                self.assertEqual(q.claim("w1", 100, **opts), ("a", 1))
                self.assertEqual(q.claim("w2", 101, **opts), ("c", 1))

    def test_retry_and_stall_refill_respect_ancestor_reservations(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            tasks = [{"id": i, "state": "candidate", "paths": [p]}
                     for i, p in zip("abc", ("src/x.py", "SRC", "src2/y.py"))]
            q.admit(tasks, set("abc"), limit=1, now=100)
            self.assertEqual(q.claim("w1", 100), ("a", 1))
            self.assertTrue(q.fail("a", "w1", 1, 101, "fixture", retryable=True, retry_delay=60))
            self.assertEqual(q.admit(tasks, set("abc"), limit=1, now=102,
                                     count_only_approved=True, stall_relief=True), ["c"])
            q.admit(tasks, set("abc"), now=102)
            self.assertEqual(q.claim("w2", 103), ("c", 1))
            idle = {}
            self.assertIsNone(q.claim("w3", 104, idle_details=idle))
            self.assertEqual(idle["idle_reason"], "retry_path_reserved")

    def test_invalid_ready_scope_does_not_consume_approved_capacity(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            tasks = [{"id": i, "state": "candidate", "paths": [i + ".py"]} for i in "ab"]
            q.admit(tasks, set("ab"), limit=1, now=100)
            with sqlite3.connect(q.path) as db:
                db.execute("UPDATE tasks SET paths='[]' WHERE id='a'")
            self.assertEqual(q.admit(tasks, set("ab"), limit=1, now=101,
                                     count_only_approved=True), ["b"])
            self.assertEqual(q.claim("w1", 102, approved_tasks=tasks), ("b", 1))

    def test_shared_completion_evidence_requires_attempt_binding(self):
        tid, token = "a", 1
        receipt = {"task_id": tid, "lease_token": token, "commit_sha": "a" * 40}
        review = {"lease_token": token, "commit_sha": "a" * 40, "approved": True,
                  "evidence": "local-tests-reviewed", "reviewer": "reviewer-1"}
        digest = durable_task_queue._completion_evidence_digest
        self.assertRegex(digest(tid, token, receipt, review), r"^[0-9a-f]{64}$")
        for bad_receipt, bad_review in (
            ({}, review), (receipt, {}), (receipt, review | {"lease_token": True}),
            (receipt, review | {"evidence": " "}), (receipt, review | {"approved": False}),
        ):
            with self.subTest(receipt=bad_receipt, review=bad_review):
                with self.assertRaisesRegex(ValueError, "invalid_queue_review_evidence"):
                    digest(tid, token, bad_receipt, bad_review)

    def test_reviewed_predecessor_releases_approved_dependent(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            predecessor = {"id": "a", "state": "candidate", "paths": ["a.py"]}
            dependent = {"id": "b", "state": "candidate", "paths": ["b.py"],
                         "depends_on": ["a"]}
            self.assertEqual(q.admit([predecessor, dependent], {"a", "b"}), ["a"])
            self.assertEqual(q.claim("author", 100, approved_tasks=[predecessor]), ("a", 1))
            receipt = {"task_id": "a", "lease_token": 1, "commit_sha": "a" * 40,
                       "publication": "local_only", "model": {"model": "writer-1"}}
            self.assertTrue(q.finish("a", "author", 1, 101, receipt))
            self.assertTrue(q.review_local("a", True, "reviewed", commit_sha=receipt["commit_sha"],
                                           reviewer="reviewer-1"))
            self.assertRegex(q.reviewed_completion_digest("a"), r"^[0-9a-f]{64}$")
            self.assertEqual(q.admit([dependent], {"b"}), ["b"])
            self.assertEqual(q.claim("author", 102, approved_tasks=[dependent]), ("b", 1))

    def test_stall_refill_distinguishes_reservations_from_other_ready_rows(self):
        for mode in ("held", "unblocked", "unknown", "corrupt", "expired", "active", "retry"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                q = DurableQueue(Path(d) / "queue.db")
                paths = ["src/held", "src/held/b", "src/held/c", "src/held", "src2/a", "src2/b"]
                if mode == "unblocked":
                    paths[1] = paths[2] = "other.py"
                tasks = [{"id": i, "state": "candidate", "paths": [p]}
                         for i, p in zip("abcdef", paths)]
                ids = set("abcdef")
                q.admit(tasks, ids, limit=1, now=100)
                self.assertEqual(q.claim("first", 100, ttl=10), ("a", 1))
                if mode in ("held", "unblocked", "corrupt"):
                    self.assertTrue(q.finish("a", "first", 1, 101, {
                        "task_id": "a", "lease_token": 1, "commit_sha": "a" * 40}))
                if mode == "unknown":
                    q.fail("a", "first", 1, 101, "uncertain", retryable=False)
                if mode == "retry":
                    q.fail("a", "first", 1, 101, "busy", retryable=True, retry_delay=60)
                if mode == "corrupt":
                    with sqlite3.connect(q.path) as db:
                        db.execute("UPDATE tasks SET paths='{' WHERE id='a'")
                q.admit(tasks, ids, limit=2, now=102)
                opts = dict(limit=2, now=110 if mode == "expired" else 103,
                            count_only_approved=True, stall_relief=True,
                            allow_unrelated_review=True)
                expected = ["e"] if mode in ("held", "active", "retry") else []
                self.assertEqual(q.admit(tasks, ids, **opts), expected)
                self.assertEqual(q.admit(tasks, ids, **opts), [])

    def test_stalled_admission_adds_one_disjoint_work_item_during_backoff(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            a = {"id": "a", "state": "candidate", "paths": ["a.py"]}
            overlap = {"id": "overlap", "state": "candidate", "paths": ["a.py"]}
            b = {"id": "b", "state": "candidate", "paths": ["b.py"]}
            c = {"id": "c", "state": "candidate", "paths": ["c.py"]}
            catalog = [a, overlap, b, c]
            ids = {task["id"] for task in catalog}
            self.assertEqual(q.admit(catalog, ids, limit=1, count_only_approved=True, now=100), ["a"])
            self.assertEqual(q.claim("w1", 100, approved_tasks=catalog), ("a", 1))
            self.assertTrue(q.fail("a", "w1", 1, 101, "temporary", retryable=True, retry_delay=60))
            self.assertEqual(q.admit(catalog, ids, limit=1, count_only_approved=True, now=102, stall_relief=True), ["b"])
            self.assertEqual(q.admit(catalog, ids, limit=1, count_only_approved=True, now=103, stall_relief=True), [])
            self.assertEqual(q.claim("w1", 103, approved_tasks=catalog), ("b", 1))

    def test_rising_verified_throughput_keeps_regular_admission_limit(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            now = int(time.time())
            a = {"id": "a", "state": "candidate", "paths": ["a.py"]}
            retry = {"id": "retry", "state": "candidate", "paths": ["retry.py"]}
            other = {"id": "other", "state": "candidate", "paths": ["other.py"]}
            self.assertEqual(q.admit([a], {"a"}, now=now), ["a"])
            self.assertEqual(q.claim("w1", now), ("a", 1))
            receipt = {"task_id": "a", "lease_token": 1, "commit_sha": "a" * 40,
                       "publication": "local_only", "model": {"model": "writer-1"}}
            self.assertTrue(q.finish("a", "w1", 1, now, receipt))
            self.assertTrue(q.review_local("a", True, "reviewed", commit_sha=receipt["commit_sha"],
                                           reviewer="reviewer-1"))
            now = int(time.time())
            self.assertEqual(q.admit([retry], {"retry"}, limit=1, now=now), ["retry"])
            self.assertEqual(q.claim("w1", now), ("retry", 1))
            self.assertTrue(q.fail("retry", "w1", 1, now, "temporary", retryable=True, retry_delay=60))
            self.assertEqual(q.admit([retry, other], {"retry", "other"}, limit=1,
                                     count_only_approved=True, now=now, stall_relief=True), [])

    def test_admission_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d)/"queue.db")
            q = DurableQueue(path)
            tasks = [{"id":"a","state":"candidate"},{"id":"b","state":"candidate","depends_on":["a"]},{"id":"c","state":"candidate"}]
            self.assertEqual(q.admit(tasks, {"a","b"}, set()), ["a"])
            self.assertEqual(DurableQueue(path).admit(tasks, {"a","b"}, set()), [])
            self.assertEqual(q.admit(tasks, {"a","b"}, {"a"}), ["b"])
    def test_expiry_and_fencing(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d)/"queue.db")
            q = DurableQueue(path)
            q.admit([{"id":"a","state":"candidate"}], {"a"}, set())
            tid, token = q.claim("w1", 100, ttl=5)
            self.assertTrue(q.lease_is_current(tid, "w1", token, 104))
            self.assertFalse(q.lease_is_current(tid, "w2", token, 104))
            self.assertFalse(q.lease_is_current(tid, "w1", token + 1, 104))
            self.assertFalse(q.lease_is_current(tid, "w1", token, 105))
            self.assertFalse(q.finish(tid,"w1",token,105))
            self.assertIsNone(q.claim("w2",105))
            self.assertFalse(q.finish(tid,"w1",token,106))
            with sqlite3.connect(path) as c:
                self.assertEqual(c.execute("SELECT state FROM tasks WHERE id='a'").fetchone()[0],"review_required")
    def test_capacity(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d)/"queue.db"))
            q.admit([{"id":x,"state":"candidate","paths":[x+".py"]} for x in "abc"], set("abc"), set())
            self.assertIsNotNone(q.claim("w1",100))
            self.assertIsNotNone(q.claim("w2",100))
            self.assertIsNone(q.claim("w3",100))
    def test_conflict_retry_review_and_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d)/"queue.db"))
            tasks = [{"id": x, "state":"candidate", "paths": paths} for x,paths in
                     (("a",["a.py"]),("b",["a.py"]),("c",["c.py"]))]
            self.assertEqual(q.admit(tasks,{"a","b","c"},set()),["a","b","c"])
            tid,token = q.claim("w1",100)
            self.assertEqual((tid,token),("a",1))
            self.assertEqual(q.claim("w2",100),("c",1))
            self.assertFalse(q.finish("a","w1",token+1,101,receipt={"pr":"x"}))
            self.assertTrue(q.fail("a","w1",token,101,"preflight",retryable=True))
            self.assertEqual(q.claim("w1",102),("a",2))
            receipt = {"commit_sha": "a" * 40, "pr_url": "https://github.com/org/repo/pull/1"}
            self.assertTrue(q.finish("a", "w1", 2, 103, receipt=receipt))
            self.assertTrue(q.review("a", True, "independent-review:case-1",
                                     reviewer="reviewer-1", **receipt))
            self.assertEqual(q.claim("w1",104),("b",1))

    def test_serial_worker_waits_for_a_review_matching_the_stored_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "queue.db")
            q = DurableQueue(path)
            tasks = [{"id": tid, "state": "candidate", "paths": [tid + ".py"]} for tid in "ab"]
            q.admit(tasks, {"a", "b"}, set())
            self.assertEqual(q.claim("w1", 100, require_review=True), ("a", 1))
            self.assertIsNone(q.claim("w2", 101, require_review=True))
            receipt = {"commit_sha": "a" * 40, "pr_url": "https://github.com/org/repo/pull/1"}
            self.assertTrue(q.finish("a", "w1", 1, 102, receipt=receipt))
            q = DurableQueue(path)
            self.assertEqual(q.pending_review(), ("a", receipt))
            self.assertIsNone(q.claim("w2", 103, require_review=True))
            with self.assertRaises(ValueError):
                q.review("a", True, "review-1", reviewer=" ", **receipt)
            for incorrect in ({"commit_sha": "b" * 40}, {"pr_url": "https://github.com/org/repo/pull/2"}):
                with self.subTest(incorrect=incorrect):
                    self.assertFalse(q.review("a", True, "review-1", reviewer="reviewer-1",
                                              **(receipt | incorrect)))
            self.assertEqual(q.completed_ids(), set())
            self.assertIsNone(q.claim("w2", 104, require_review=True))
            self.assertTrue(q.review("a", True, "review-1", reviewer="reviewer-1", **receipt))
            self.assertFalse(q.review("a", True, "review-1", reviewer="reviewer-1", **receipt))
            self.assertEqual(q.completed_ids(), {"a"})
            self.assertEqual(q.claim("w2", 105, require_review=True), ("b", 1))

    def test_serial_worker_leaves_later_tasks_unclaimed_after_an_expired_lease(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d) / "queue.db"))
            tasks = [{"id": tid, "state": "candidate", "paths": [tid + ".py"]} for tid in "ab"]
            q.admit(tasks, {"a", "b"}, set())
            self.assertEqual(q.claim("w1", 100, ttl=5, require_review=True), ("a", 1))
            executions = []

            def execute(tid, token):
                executions.append((tid, token))
                return {}

            result = run_once(q, "w2", lambda: 105, execute, lambda *args: True, require_review=True)
            self.assertEqual(result, {"state": "idle"})
            self.assertEqual(executions, [])
            self.assertIsNone(q.pending_review())

    def test_idle_diagnostics_use_the_actual_claim_decision(self):
        def item(tid, path=None, deps=()):
            return {"id": tid, "state": "candidate", "paths": [path or tid + ".py"],
                    "depends_on": list(deps)}

        a, b, c = (item(tid) for tid in "abc")
        overlap = item("b", "a.py")
        dependency = item("d", deps=("a",))

        def seed(q, *tasks):
            q.admit(tasks, {t["id"] for t in tasks}, now=100)

        def awaiting_review(q):
            seed(q, a, b)
            self.assertEqual(q.claim("first", 100), ("a", 1))
            self.assertTrue(q.finish("a", "first", 1, 101, {
                "task_id": "a", "lease_token": 1, "commit_sha": "a" * 40,
            }))

        def full_capacity(q):
            seed(q, a, b, c)
            self.assertEqual(q.claim("first", 100), ("a", 1))
            self.assertEqual(q.claim("second", 100), ("b", 1))

        def path_held(q):
            seed(q, a, overlap)
            self.assertEqual(q.claim("first", 100), ("a", 1))

        def retry(q, *more):
            seed(q, a, *more)
            self.assertEqual(q.claim("first", 100), ("a", 1))
            self.assertTrue(q.fail("a", "first", 1, 101, "fixture",
                                   retryable=True, retry_delay=60))

        scenarios = [
            ("no_ready_work", lambda q: None, {}),
            ("no_approved_work", lambda q: None, {"approved_tasks": []}),
            ("scope_missing_or_changed", lambda q: seed(q, a), {"approved_tasks": []}),
            ("dependency_review_missing", lambda q: seed(q, dependency),
             {"approved_tasks": [dependency]}),
            ("awaiting_independent_review", awaiting_review, {"require_review": True}),
            ("author_capacity", full_capacity, {}),
            ("path_reserved", path_held, {}),
            ("retry_not_due", retry, {}),
            ("retry_path_reserved", lambda q: retry(q, overlap), {}),
            ("worker_has_lease", path_held, {"worker": "first"}),
        ]
        for reason, prepare, opts in scenarios:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as d:
                q = DurableQueue(Path(d) / "queue.db")
                prepare(q)
                opts = dict(opts)
                worker = opts.pop("worker", "next")
                def dispatch(*_):
                    self.fail("idle diagnostics must not dispatch")
                before = q.path.read_bytes()
                result = run_once(q, worker, lambda: 102, dispatch, lambda *_: False,
                                  include_idle_reason=True, **opts)
                self.assertEqual(result, {"state": "idle", "idle_reason": reason})
                self.assertEqual(q.path.read_bytes(), before)

    def test_idle_diagnostics_preserve_expired_unknown_effect_reconciliation(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            q.admit([{"id": tid, "state": "candidate", "paths": [tid + ".py"]}
                     for tid in "ab"], {"a", "b"}, now=100)
            self.assertEqual(q.claim("first", 100, ttl=1), ("a", 1))
            def dispatch(*_):
                self.fail("an expired unknown effect must not dispatch unrelated work")
            result = run_once(q, "next", lambda: 102, dispatch, lambda *_: False,
                              require_review=True, allow_unrelated_review=True,
                              include_idle_reason=True)
            self.assertEqual(result, {"state": "idle", "idle_reason": "reconciliation_required"})
            self.assertIsNone(q.pending_review())
            with sqlite3.connect(q.path) as db:
                self.assertEqual(dict(db.execute("SELECT id,state FROM tasks")),
                                 {"a": "review_required", "b": "ready"})

    def test_idle_diagnostics_leave_successful_claim_result_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            q.admit([{"id": "a", "state": "candidate", "paths": ["a.py"]}], {"a"}, now=100)
            def execute(tid, token):
                return {"task_id": tid, "lease_token": token, "commit_sha": "a" * 40}
            self.assertEqual(run_once(q, "w", lambda: 102, execute, lambda *_: True,
                                      include_idle_reason=True),
                             {"state": "awaiting_review", "task_id": "a"})

    def test_adapter_rejects_invalid_receipt_without_replay(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d)/"queue.db"))
            q.admit([{"id":"a","state":"candidate"}],{"a"},set())
            result=run_once(q,"w",lambda:100,lambda tid,token:{},lambda *args:False)
            self.assertEqual(result["state"],"invalid_receipt")
            self.assertIsNone(q.claim("w2",101))

    def test_adapter_reports_a_stale_lease_instead_of_authorizing_retry(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d) / "queue.db"))
            q.admit([{"id": "a", "state": "candidate"}], {"a"}, set())
            clock = iter((100, 400))

            def preflight(tid, token):
                raise SafeRetry()

            result = run_once(q, "w1", lambda: next(clock), preflight, lambda *args: True,
                              require_review=True)
            self.assertEqual(result, {"state": "stale_lease", "task_id": "a"})
            self.assertIsNone(q.claim("w2", 401, require_review=True))

    def test_review_wait_only_blocks_overlapping_paths_and_dependencies(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "queue.db"
            q = DurableQueue(path)
            tasks = [
                {"id": "first", "state": "candidate", "paths": ["first.py"]},
                {"id": "overlap", "state": "candidate", "paths": ["first.py"]},
                {"id": "dependent", "state": "candidate", "paths": ["dependent.py"],
                 "depends_on": ["first"]},
                {"id": "separate", "state": "candidate", "paths": ["separate.py"]},
            ]
            ids = {task["id"] for task in tasks}
            self.assertEqual(q.admit(tasks, ids, set()), ["first", "overlap", "separate"])
            kwargs = {"require_review": True, "allow_unrelated_review": True}
            self.assertEqual(q.claim("author", 100, **kwargs), ("first", 1))
            first = {"commit_sha": "abc", "pr_url": "https://example.invalid/pr/1"}
            self.assertTrue(q.finish("first", "author", 1, 101, first))
            q = DurableQueue(path)
            self.assertEqual(q.claim("author", 102, **kwargs), ("separate", 1))
            self.assertIsNone(q.claim("author", 103, **kwargs))

    def test_review_backoff_releases_review_lane_without_releasing_path(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            tasks = [{"id": name, "state": "candidate", "paths": [name + ".py"]} for name in ("a", "b")]
            q.admit(tasks, {"a", "b"}, set())
            for name in ("a", "b"):
                self.assertEqual(q.claim("author", 100), (name, 1))
                q.finish(name, "author", 1, 101, {"task": name})
            q.defer_review("a", 110, "provider_unavailable", delay=30)
            self.assertEqual(q.pending_review(now=110)[0], "b")
            self.assertEqual(q.pending_review(now=140)[0], "a")

    def test_known_failure_retries_once_after_restart_and_then_releases_capacity(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "queue.db"
            q = DurableQueue(path)
            tasks = [{"id": name, "state": "candidate", "paths": ["shared.py"]} for name in ("a", "b")]
            q.admit(tasks, {"a", "b"}, set())
            kwargs = {"require_review": True, "allow_unrelated_review": True}
            self.assertEqual(q.claim("author", 100, **kwargs), ("a", 1))
            q.fail("a", "author", 1, 101, "offline_tests", retryable=True, retry_delay=30)
            q = DurableQueue(path)
            # Delayed work keeps its files reserved while the earlier task is retryable.
            self.assertIsNone(q.claim("author", 130, **kwargs))
            self.assertEqual(q.claim("author", 131, **kwargs), ("a", 2))
            q.fail("a", "author", 2, 132, "offline_tests", retryable=True, retry_delay=30)
            self.assertEqual(q.claim("author", 133, **kwargs), ("b", 1))

    def test_review_lane_does_not_increase_author_slots(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            tasks = [{"id": name, "state": "candidate", "paths": [name + ".py"]} for name in ("a", "b")]
            q.admit(tasks, {"a", "b"}, set())
            options = {"require_review": True, "allow_unrelated_review": True}
            self.assertEqual(q.claim("author", 100, **options), ("a", 1))
            self.assertIsNone(q.claim("duplicate-process", 101, **options))
            q.finish("a", "author", 1, 102, {"task": "a"})
            self.assertEqual(q.claim("author", 103, **options), ("b", 1))

    def test_unknown_effect_without_verified_scope_remains_a_global_gate(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            tasks = [{"id": name, "state": "candidate", "paths": [name + ".py"]} for name in ("a", "b")]
            q.admit(tasks, {"a", "b"}, set())
            options = {"require_review": True, "allow_unrelated_review": True}
            self.assertEqual(q.claim("author", 100, ttl=2, **options), ("a", 1))
            self.assertIsNone(q.claim("author", 102, **options))

    def test_unknown_effect_with_fenced_branch_holds_only_its_paths(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(Path(d) / "queue.db")
            tasks = [{"id": name, "state": "candidate", "paths": [path]}
                     for name, path in (("a", "a.py"), ("overlap", "a.py"), ("b", "b.py"))]
            q.admit(tasks, {"a", "overlap", "b"}, set())
            options = {"require_review": True, "allow_unrelated_review": True}
            self.assertEqual(q.claim("author", 100, ttl=5, **options), ("a", 1))
            self.assertFalse(q.mark_publication_scope("a", "other", 1, 101, "haru/dev-a-1"))
            self.assertTrue(q.mark_publication_scope("a", "author", 1, 101, "haru/dev-a-1"))
            self.assertEqual(q.claim("author", 105, **options), ("b", 1))
