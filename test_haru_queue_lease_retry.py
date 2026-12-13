"""Offline regressions of the existing DurableQueue; no external calls."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from durable_task_queue import DurableQueue
from durable_worker_adapter import SafeRetry, run_once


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

    def test_explicit_key_rejects_alias_without_transferring_task_identity(self):
        task = {"id": "a", "state": "candidate", "paths": ["a.py"], "dedup_key": "import:123"}
        self.assertEqual(self.q.admit([task], {"a"}, set()), ["a"])
        reopened = DurableQueue(self.path)
        self.assertEqual(reopened.admit([task], {"a"}, set()), [])
        with self.assertRaisesRegex(ValueError, r"^task_duplicate_key:a$"):
            reopened.admit([dict(task, id="alias")], {"alias"}, set())
        with self.assertRaisesRegex(ValueError, r"^task_dedup_key_conflict:a$"):
            reopened.admit([dict(task, id="alias", paths=["b.py"])], {"alias"}, set())
        self.assertIsNone(reopened.task("alias"))
        self.assertEqual(reopened.completed_ids(), set())
        self.assertEqual(reopened.claim("w", 100), ("a", 1))

    def test_different_keys_and_unkeyed_rows_keep_separate_identities(self):
        base = {"state": "candidate", "paths": ["shared.py"], "title": "same title"}
        tasks = [dict(base, id="a", dedup_key="source:1"),
                 dict(base, id="b", dedup_key="other:1"),
                 dict(base, id="c"), dict(base, id="d")]
        self.assertEqual(self.q.admit(tasks, {"a", "b", "c", "d"}, set()), ["a", "b", "c", "d"])

    def test_dedup_conflict_rolls_back_batch_and_event(self):
        owner = {"id": "a", "state": "candidate", "paths": ["a.py"], "dedup_key": "source:1"}
        self.q.admit([owner], {"a"}, set())
        new = dict(owner, id="b", dedup_key="source:2")
        conflict = dict(owner, id="c", paths=["c.py"])
        with self.assertRaisesRegex(ValueError, r"^task_dedup_key_conflict:a$"):
            self.q.admit([new, conflict], {"b", "c"}, set())
        self.assertIsNone(self.q.task("b"))
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT task_id FROM events").fetchall(), [("a",)])
        self.assertEqual(self.q.admit([new], {"b"}, set()), ["b"])

    def test_concurrent_distinct_ids_cannot_both_admit_same_key(self):
        base = {"state": "candidate", "paths": ["a.py"], "dedup_key": "source:1"}

        def admit(ident):
            queue = DurableQueue(self.path)
            try:
                return queue.admit([dict(base, id=ident)], {ident}, set())[0]
            except ValueError as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(admit, ("a", "b")))
        winner, = [value for value in outcomes if value in {"a", "b"}]
        self.assertIn("task_duplicate_key:" + winner, outcomes)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT id FROM tasks").fetchall(), [(winner,)])
            self.assertEqual(db.execute("SELECT task_id FROM events").fetchall(), [(winner,)])

    def test_invalid_keys_are_rejected(self):
        for key in ("no-namespace", "source:", "source:one two", "source:a/b", True, []):
            row = {"id": "a", "state": "candidate", "paths": ["a.py"], "dedup_key": key}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "invalid_task_dedup_key"):
                self.q.admit([row], {"a"}, set())
        self.assertIsNone(self.q.task("a"))

    def test_existing_database_migrates_without_backfilling_keys(self):
        legacy = self.path.with_name("legacy.db")
        with sqlite3.connect(legacy) as db:
            db.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, state TEXT NOT NULL, "
                       "token INTEGER NOT NULL DEFAULT 0, worker TEXT, expires INTEGER)")
            db.execute("INSERT INTO tasks(id,state) VALUES('old','completed')")
        with ThreadPoolExecutor(max_workers=2) as pool:
            queues = list(pool.map(DurableQueue, [legacy, legacy]))
        queue = queues[0]
        self.assertEqual(queue.completed_ids(), {"old"})
        row = {"id": "new", "state": "candidate", "paths": ["a.py"], "dedup_key": "source:1"}
        self.assertEqual(queue.admit([row], {"new"}, queue.completed_ids()), ["new"])
        with sqlite3.connect(legacy) as db:
            self.assertEqual(db.execute("SELECT id,dedup_key FROM tasks ORDER BY id").fetchall(),
                             [("new", "source:1"), ("old", None)])

    def test_publication_reservation_has_one_winner_across_connections(self):
        self.admit([("a", "a.py")])
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        other = DurableQueue(self.path)
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(
                lambda queue: queue.mark_publication_scope("a", "w", 1, 101, "haru/dev-a-1"),
                (self.q, other),
            ))
        self.assertEqual(sorted(outcomes), [False, True])
        self.assertFalse(other.mark_publication_scope("a", "w", 1, 102, "haru/dev-a-1"))
        self.assertEqual(other.fail("a", "w", 1, 103, "unknown outcome", retryable=True,
                                    return_state=True), "review_required")
        self.assertIsNone(self.q.claim("another", 104))

    def test_stale_generation_and_exact_expiry_cannot_reserve_publication(self):
        self.admit([("a", "a.py")])
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        self.assertTrue(self.q.fail("a", "w", 1, 101, "preflight", retryable=True))
        other = DurableQueue(self.path)
        self.assertEqual(other.claim("w", 102, ttl=5), ("a", 2))
        self.assertFalse(self.q.mark_publication_scope("a", "w", 1, 103, "haru/dev-a-1"))
        self.assertFalse(self.q.mark_publication_scope("a", "w", 2, 107, "haru/dev-a-2"))

    def test_direct_admit_rejects_string_nested_and_self_dependencies(self):
        base = {"id": "a", "state": "candidate", "paths": ["a.py"]}
        for depends_on in ("b", [["b"]], [4], [""]):
            row = dict(base, depends_on=depends_on)
            with self.subTest(depends_on=depends_on), self.assertRaisesRegex(
                ValueError, "^invalid_depends_on:a$"
            ):
                self.q.admit([row], {"a"}, {"b"})
        with self.assertRaisesRegex(ValueError, "^self_dependency:a$"):
            self.q.admit([dict(base, depends_on=["a"])], {"a"}, set())
        self.assertIsNone(self.q.task("a"))

    def test_valid_dependency_remains_blocked_until_completed(self):
        task = {"id": "a", "state": "candidate", "paths": ["a.py"], "depends_on": ["b"]}
        self.assertEqual(self.q.admit([task], {"a"}, set()), [])
        self.assertEqual(self.q.admit([task], {"a"}, {"b"}), ["a"])

    def test_admission_waits_for_independent_review_of_every_dependency(self):
        prereq = {"id": "p", "state": "candidate", "paths": ["p.py"]}
        second = {"id": "q", "state": "candidate", "paths": ["q.py"]}
        next_task = {"id": "n", "state": "candidate", "paths": ["n.py"],
                     "depends_on": ["p", "q"]}
        self.q.admit([prereq, second], {"p", "q"})
        self.assertEqual(self.q.claim("w", 100, approved_tasks=[prereq]), ("p", 1))
        receipt = {"task_id": "p", "lease_token": 1, "publication": "local_only",
                   "commit_sha": "a" * 40, "model": {"model": "author"}}
        self.assertTrue(self.q.finish("p", "w", 1, 101, receipt))
        self.assertEqual(self.q.admit([next_task], {"n"}), [])
        self.assertTrue(self.q.review_local("p", True, "checked", commit_sha="a" * 40,
                                           reviewer="reviewer"))
        self.assertEqual(self.q.admit([next_task], {"n"}), [])
        self.assertEqual(self.q.claim("w", 102, approved_tasks=[second]), ("q", 1))
        second_receipt = dict(receipt, task_id="q", commit_sha="b" * 40)
        self.assertTrue(self.q.finish("q", "w", 1, 103, second_receipt))
        self.assertEqual(self.q.admit([next_task], {"n"}), [])
        self.assertTrue(self.q.review_local("q", True, "checked", commit_sha="b" * 40,
                                           reviewer="reviewer"))
        self.assertEqual(self.q.admit([next_task], {"n"}), ["n"])
        self.assertEqual(self.q.claim("w", 104, approved_tasks=[next_task]), ("n", 1))

    def test_unreadable_history_holds_dependents_without_blocking_other_work(self):
        bad = "[" * 10000 + "0" + "]" * 10000
        with sqlite3.connect(self.path) as db:
            for tid, receipt, review in (("p", bad, "{}"), ("q", "{}", bad)):
                db.execute("INSERT INTO tasks(id,state,token,receipt) VALUES(?,'completed',1,?)",
                           (tid, receipt))
                db.execute("INSERT INTO development_completions VALUES(?,90)", (tid,))
                db.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'independent_review',?)",
                           (tid, review))
        blocked = {"id": "b", "state": "candidate", "paths": ["b.py"], "depends_on": ["p", "q"]}
        free = {"id": "a", "state": "candidate", "paths": ["a.py"]}
        tasks = [blocked, free]
        self.assertEqual(self.q.admit(tasks, {"a", "b"}), ["a"])
        self.assertEqual(self.q.claim("w", 100, approved_tasks=tasks), ("a", 1))
        for tid in ("p", "q"):
            with self.assertRaisesRegex(ValueError, "invalid_queue_review_evidence"):
                self.q.reviewed_completion_digest(tid)

    def test_unreadable_receipt_cannot_be_approved_directly(self):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO tasks(id,state,receipt) VALUES('a','awaiting_review',?)",
                       ("[" * 10000 + "0" + "]" * 10000,))
        self.assertFalse(self.q.review_local("a", True, "check", commit_sha="a" * 40,
                                             reviewer="independent"))
        self.assertEqual(self.q.completed_ids(), set())

    def test_legacy_completion_marker_cannot_release_dependency(self):
        next_task = {"id": "n", "state": "candidate", "paths": ["n.py"],
                     "depends_on": ["legacy"]}
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO tasks(id,state) VALUES('legacy','completed')")
            db.execute("INSERT INTO development_completions VALUES('legacy',102)")
        self.assertEqual(self.q.completed_ids(), {"legacy"})
        self.assertEqual(self.q.admit([next_task], {"n"}), [])
        self.assertEqual(self.q.admit([next_task], {"n"}, {"legacy"}), ["n"])
        self.assertIsNone(self.q.claim("w", 103, approved_tasks=[next_task]))

    def test_approved_claim_rechecks_review_evidence_for_already_ready_task(self):
        dependent = {"id": "n", "state": "candidate", "paths": ["shared.py"],
                     "depends_on": ["p"]}
        independent = {"id": "i", "state": "candidate", "paths": ["shared.py"]}
        self.assertEqual(self.q.admit([dependent, independent], {"n", "i"}, {"p"}), ["n", "i"])
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO tasks(id,state) VALUES('p','completed')")
            # A retry whose prerequisite is unverified must not reserve the shared path.
            db.execute("UPDATE tasks SET attempts=1, retry_after=200 WHERE id='n'")
        self.assertEqual(self.q.claim("w", 100, approved_tasks=[dependent, independent]), ("i", 1))
        self.assertIsNone(self.q.claim("other", 201, approved_tasks=[dependent]))

    def test_ready_cancellation_is_durable_and_never_completes_dependency(self):
        first = {"id": "a", "state": "candidate", "paths": ["a.py"]}
        dependent = {"id": "b", "state": "candidate", "paths": ["b.py"], "depends_on": ["a"]}
        self.q.admit([first], {"a"})
        self.assertEqual(self.q.cancel("a", 100), "cancelled")
        reopened = DurableQueue(self.path)
        self.assertEqual(reopened.cancel("a", 101), "cancelled")
        self.assertEqual(reopened.admit([first, dependent], {"a", "b"}), [])
        self.assertIsNone(reopened.claim("w", 102))
        self.assertEqual(reopened.completed_ids(), set())
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE kind='cancelled'").fetchone()[0], 1)

    def test_lease_cancellation_fences_old_worker_before_publication(self):
        self.admit([("a", "a.py")])
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        self.assertEqual(DurableQueue(self.path).cancel("a", 101), "cancelled")
        self.assertFalse(self.q.heartbeat("a", "w", 1, 102))
        self.assertFalse(self.q.finish("a", "w", 1, 102, {}))
        self.assertFalse(self.q.mark_publication_scope("a", "w", 1, 102, "haru/dev-a-1"))
        self.assertFalse(self.q.fail("a", "w", 1, 102, "transient", retryable=True))
        self.assertIsNone(self.q.claim("w", 103))

    def test_cancellation_during_or_after_publication_reservation_holds_scope(self):
        self.admit([("a", "a.py")])
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        other = DurableQueue(self.path)
        with ThreadPoolExecutor(max_workers=2) as pool:
            publication = pool.submit(self.q.mark_publication_scope, "a", "w", 1, 101, "haru/dev-a-1")
            cancellation = pool.submit(other.cancel, "a", 101)
        reserved, result = publication.result(), cancellation.result()
        self.assertEqual(result, "review_required" if reserved else "cancelled")
        self.assertEqual(other.cancel("a", 102), result)
        with sqlite3.connect(self.path) as db:
            scope, = db.execute("SELECT publication_ref FROM tasks WHERE id='a'").fetchone()
        self.assertEqual(scope, "haru/dev-a-1" if reserved else None)

    def test_reserved_and_expired_leases_require_reconciliation(self):
        self.admit([("a", "a.py"), ("b", "b.py")])
        self.assertEqual(self.q.claim("w", 100, ttl=5), ("a", 1))
        self.assertEqual(self.q.claim("other", 100), ("b", 1))
        self.assertTrue(self.q.mark_publication_scope("b", "other", 1, 101, "haru/dev-b-1"))
        self.assertEqual(self.q.cancel("b", 102), "review_required")
        self.assertEqual(self.q.cancel("a", 105), "review_required")
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT id,state,publication_ref FROM tasks ORDER BY id").fetchall(),
                             [("a", "review_required", None), ("b", "review_required", "haru/dev-b-1")])

    def test_cancellation_leaves_review_receipt_intact(self):
        self.admit([("a", "a.py")])
        self.q.claim("w", 100)
        receipt = {"publication": "local_only", "commit_sha": "a" * 40}
        self.assertTrue(self.q.finish("a", "w", 1, 101, receipt))
        self.assertEqual(self.q.cancel("a", 102), "not_cancellable")
        self.assertEqual(self.q.pending_review(), ("a", receipt))
        self.assertEqual(self.q.cancel("missing", 102), "not_found")

    def test_safe_retry_backoff_is_persisted_and_capped(self):
        self.admit([("a", "a.py")])

        def no_effect(task_id, token):
            raise SafeRetry("preflight")

        for start, delay in ((100, 30), (130, 60), (190, 120), (310, 120)):
            result = run_once(DurableQueue(self.path), "w", lambda: start, no_effect,
                              lambda *_: False, max_attempts=5)
            self.assertEqual(result, {"state": "safe_retry", "task_id": "a"})
            self.assertIsNone(self.q.claim("w", start + delay - 1))
        self.assertEqual(run_once(self.q, "w", lambda: 430, no_effect, lambda *_: False,
                                  max_attempts=5), {"state": "failed", "task_id": "a"})
        self.assertIsNone(self.q.claim("w", 600))

    def test_invalid_backoff_never_changes_active_lease(self):
        self.admit([("a", "a.py")])
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        for base, cap in ((True, 120), (30, True), (0, 120), (30, 20)):
            with self.subTest(base=base, cap=cap), self.assertRaisesRegex(ValueError, "invalid_retry_backoff"):
                self.q.fail("a", "w", 1, 101, "preflight", retryable=True,
                            retry_delay=base, retry_delay_cap=cap)
        self.assertTrue(self.q.lease_is_current("a", "w", 1, 102))

    def test_higher_priority_selected_first_and_ties_use_fifo(self):
        tasks = [{"id": ident, "state": "candidate", "paths": [ident + ".py"],
                  "priority": priority}
                 for ident, priority in (("older", 0), ("high-first", 8), ("high-second", 8))]
        self.q.admit(tasks, {row["id"] for row in tasks}, now=100)
        reopened = DurableQueue(self.path)
        self.assertEqual(reopened.claim("w", 101, approved_tasks=tasks), ("high-first", 1))
        self.assertEqual(self.q.claim("other", 101, approved_tasks=tasks), ("high-second", 1))

    def test_aging_reaches_maximum_and_older_work_wins_tie_after_restart(self):
        low = {"id": "older", "state": "candidate", "paths": ["old.py"]}
        high = {"id": "newer", "state": "candidate", "paths": ["new.py"], "priority": 10}
        self.q.admit([low], {"older"}, now=100)
        self.q.admit([high], {"newer"}, now=700)
        self.assertEqual(DurableQueue(self.path).claim("w", 700, approved_tasks=[low, high]),
                         ("older", 1))

    def test_priority_cannot_override_approval_or_delayed_path_reservation(self):
        retry = {"id": "retry", "state": "candidate", "paths": ["shared.py"]}
        self.q.admit([retry], {"retry"}, now=100)
        self.assertEqual(self.q.claim("w", 100), ("retry", 1))
        self.assertTrue(self.q.fail("retry", "w", 1, 101, "preflight",
                                    retryable=True, retry_delay=30))
        held = {"id": "held", "state": "candidate", "paths": ["shared.py"], "priority": 10}
        revoked = {"id": "revoked", "state": "candidate", "paths": ["other.py"], "priority": 10}
        available = {"id": "available", "state": "candidate", "paths": ["open.py"]}
        self.q.admit([held, revoked, available], {"held", "revoked", "available"}, now=102)
        self.assertEqual(self.q.claim("other", 130, approved_tasks=[retry, held, available]),
                         ("available", 1))

    def test_priority_validation_and_legacy_rows_preserve_order(self):
        for priority in (True, -1, 11, 1.5, "3"):
            task = {"id": "bad", "state": "candidate", "paths": ["bad.py"], "priority": priority}
            with self.subTest(priority=priority), self.assertRaisesRegex(ValueError, "invalid_task_priority"):
                self.q.admit([task], {"bad"})
        with sqlite3.connect(self.path) as db:
            db.executemany("INSERT INTO tasks(id,state,paths) VALUES(?,?,?)",
                           [("legacy1", "ready", '["a.py"]'), ("legacy2", "ready", '["b.py"]')])
        self.assertEqual(self.q.claim("w", 101), ("legacy1", 1))
        self.assertEqual(self.q.claim("other", 101), ("legacy2", 1))

    def test_finish_rejects_mismatched_or_partially_bound_receipt(self):
        self.admit([("a", "a.py")])
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        for receipt in ({"task_id": "b", "lease_token": 1},
                        {"task_id": "a", "lease_token": True},
                        {"task_id": "a", "lease_token": 2},
                        {"task_id": "a"}, {"lease_token": 1}, "invalid"):
            with self.subTest(receipt=receipt):
                self.assertFalse(self.q.finish("a", "w", 1, 101, receipt))
        self.assertFalse(self.q.finish("a", "w", True, 101))
        self.assertTrue(self.q.lease_is_current("a", "w", 1, 102))
        self.assertIsNone(self.q.pending_review())
        self.assertTrue(self.q.finish("a", "w", 1, 103, {"task_id": "a", "lease_token": 1}))

    def test_legacy_archive_receipt_requires_matching_hash_and_integer_lease(self):
        digest = "a" * 64
        tid = "zip:" + digest
        self.admit([(tid, tid)])
        self.assertEqual(self.q.claim("w", 100), (tid, 1))
        self.assertFalse(self.q.finish(tid, "w", 1, 101,
                                       {"archive_sha256": "b" * 64, "lease_token": 1}))
        self.assertFalse(self.q.finish(tid, "w", 1, 101,
                                       {"archive_sha256": digest, "lease_token": True}))
        self.assertTrue(self.q.finish(tid, "w", 1, 101,
                                      {"archive_sha256": digest, "lease_token": 1}))

    def test_review_rejects_bad_historical_binding_and_keeps_legacy_receipt_contract(self):
        self.admit([("a", "a.py")])
        self.q.claim("w", 100)
        receipt = {"publication": "local_only", "commit_sha": "a" * 40,
                   "model": {"model": "author"}}
        self.assertTrue(self.q.finish("a", "w", 1, 101, receipt))
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE tasks SET receipt=? WHERE id='a'",
                       (json.dumps(dict(receipt, task_id="a", lease_token=True)),))
        self.assertFalse(self.q.review_local("a", True, "checked", commit_sha="a" * 40,
                                            reviewer="reviewer"))
        self.assertEqual(self.q.completed_ids(), set())
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE tasks SET receipt=? WHERE id='a'", (json.dumps(receipt),))
        self.assertTrue(self.q.review_local("a", True, "checked", commit_sha="a" * 40,
                                           reviewer="reviewer"))

    def test_nonfinite_leases_rejected(self):
        self.admit([("a", "a.py")])
        for ttl in (True, float("nan"), float("inf"), 0):
            with self.assertRaises(ValueError):
                self.q.claim("w", 100, ttl=ttl)
        self.assertEqual(self.q.claim("w", 100), ("a", 1))
        with self.assertRaises(ValueError):
            self.q.heartbeat("a", "w", 1, 101, ttl=float("inf"))
        self.assertTrue(self.q.lease_is_current("a", "w", 1, 101))

    def test_blocked_historical_ready_row_does_not_consume_approved_capacity(self):
        stale = {"id": "stale", "state": "candidate", "paths": ["stale.py"],
                 "depends_on": ["prereq"]}
        fresh = {"id": "fresh", "state": "candidate", "paths": ["fresh.py"]}
        self.assertEqual(self.q.admit([stale], {"stale"}, {"prereq"}, limit=1), ["stale"])
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO tasks(id,state) VALUES('prereq','completed')")
        current = [stale, fresh]
        self.assertEqual(self.q.admit(current, {"stale", "fresh"}, limit=1,
                                      count_only_approved=True), ["fresh"])
        self.assertEqual(self.q.claim("worker", 100, approved_tasks=current), ("fresh", 1))
        self.assertEqual(self.q.task("stale"), stale)

    def test_ready_capacity_is_recomputed_when_dependency_becomes_verified(self):
        stale = {"id": "stale", "state": "candidate", "paths": ["stale.py"],
                 "depends_on": ["prereq"]}
        fresh = {"id": "fresh", "state": "candidate", "paths": ["fresh.py"]}
        self.q.admit([stale], {"stale"}, {"prereq"})
        prereq = {"id": "prereq", "state": "candidate", "paths": ["prereq.py"]}
        self.assertEqual(self.q.admit([prereq], {"prereq"}), ["prereq"])
        self.assertEqual(self.q.claim("author", 90, approved_tasks=[prereq]), ("prereq", 1))
        receipt = {"task_id": "prereq", "lease_token": 1, "publication": "local_only",
                   "commit_sha": "a" * 40, "model": {"model": "author"}}
        self.assertTrue(self.q.finish("prereq", "author", 1, 91, receipt))
        self.assertTrue(self.q.review_local("prereq", True, "checked",
                                           commit_sha=receipt["commit_sha"], reviewer="reviewer"))
        self.assertEqual(self.q.admit([stale, fresh], {"stale", "fresh"}, limit=1,
                                      count_only_approved=True), [])
        self.assertEqual(self.q.claim("worker", 101, approved_tasks=[stale, fresh]), ("stale", 1))

    def test_raw_capacity_and_eligible_delayed_retry_keep_consuming_slots(self):
        stale = {"id": "stale", "state": "candidate", "paths": ["stale.py"],
                 "depends_on": ["prereq"]}
        fresh = {"id": "fresh", "state": "candidate", "paths": ["fresh.py"]}
        self.q.admit([stale], {"stale"}, {"prereq"})
        self.assertEqual(self.q.admit([fresh], {"fresh"}, limit=1), [])
        self.q.cancel("stale", 100)
        retry = {"id": "retry", "state": "candidate", "paths": ["retry.py"]}
        self.q.admit([retry], {"retry"})
        self.assertEqual(self.q.claim("worker", 101), ("retry", 1))
        self.assertTrue(self.q.fail("retry", "worker", 1, 102, "preflight",
                                    retryable=True, retry_delay=30))
        self.assertEqual(self.q.admit([retry, fresh], {"retry", "fresh"}, limit=1,
                                      count_only_approved=True, now=103), [])

    def test_counting_and_admission_are_atomic_across_connections(self):
        stale = {"id": "stale", "state": "candidate", "paths": ["stale.py"],
                 "depends_on": ["missing"]}
        self.q.admit([stale], {"stale"}, {"missing"})
        tasks = [{"id": ident, "state": "candidate", "paths": [ident + ".py"]}
                 for ident in ("first", "second")]
        approved = {"stale", "first", "second"}

        def admit(task):
            queue = DurableQueue(self.path)
            return queue.admit([stale, task], approved, limit=1, count_only_approved=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(admit, tasks))
        self.assertEqual(sum(map(len, results)), 1)

    def test_approved_capacity_ignores_revoked_ready_rows(self):
        self.admit([("a", "a.py"), ("b", "b.py")])
        c = {"id": "c", "state": "candidate", "paths": ["c.py"]}
        self.assertEqual(self.q.admit([c], {"c"}, set(), limit=1,
                                      count_only_approved=True), ["c"])
        self.assertEqual(self.q.claim("w", 100, approved_tasks=[c]), ("c", 1))


if __name__ == "__main__":
    unittest.main()
