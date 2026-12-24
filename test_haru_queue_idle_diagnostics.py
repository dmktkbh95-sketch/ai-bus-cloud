"""Regression fixtures for H300-041/046/056 inventory diagnostics."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from autonomous_code_loop import _approved_tasks, admit_approved
from durable_task_queue import DurableQueue
from queue_idle_diagnostics import explain_queue


class QueueDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.catalog = self.root / "catalog.json"
        self.approval = self.root / "approvals.json"
        self.db = self.root / "queue.db"
        self.q = DurableQueue(self.db)

    def configure(self, ids, dependencies=None, same_path=False):
        items = [{"id": i, "state": "candidate",
                  "depends_on": (dependencies or {}).get(i, [])} for i in ids]
        raw = json.dumps({"items": items}).encode()
        self.catalog.write_bytes(raw)
        self.approval.write_text(json.dumps({
            "catalog_sha256": hashlib.sha256(raw).hexdigest(),
            "approved": [{"id": i, "approved": True,
                          "paths": ["personal-agent/server/" + ("same" if same_path else i.lower()) + ".py"],
                          "tests": ["test_fixture.py"]} for i in ids]}))
        return _approved_tasks(self.catalog, self.approval)

    def inspect(self, now=100, slots=1):
        return explain_queue(self.db, self.catalog, self.approval, now=now, slots=slots)

    def test_full_review_bound_queue_refills_one_independent_approved_task(self):
        from autonomous_code_loop import _admit_tasks
        ids = ["HOLD"] + [f"J{i}" for i in range(50)] + ["BLOCKED", "FREE", "NEXT"]
        self.configure(ids, {"BLOCKED": ["HOLD"]}, same_path=True)
        manifest = json.loads(self.approval.read_text())
        for item in manifest["approved"][51:]:
            item["paths"] = ["personal-agent/server/" + item["id"].lower() + ".py"]
        self.approval.write_text(json.dumps(manifest))
        tasks = _approved_tasks(self.catalog, self.approval)
        self.q.admit(tasks, set(ids), limit=1, now=100)
        self.assertEqual(self.q.claim("first", 100), ("HOLD", 1))
        self.assertTrue(self.q.finish("HOLD", "first", 1, 101, {
            "task_id": "HOLD", "lease_token": 1, "commit_sha": "a" * 40}))
        self.assertEqual(_admit_tasks(self.q, tasks), ids[1:51])
        opts = dict(require_review=True, allow_unrelated_review=True, approved_tasks=tasks)
        self.assertIsNone(self.q.claim("second", 102, **opts))
        self.assertEqual(_admit_tasks(self.q, tasks), [])  # serial lane
        self.assertEqual(_admit_tasks(self.q, tasks, allow_unrelated_review=True), ["FREE"])
        self.assertEqual(_admit_tasks(self.q, tasks, allow_unrelated_review=True), [])
        self.assertEqual(self.inspect(now=103)["eligible_ready_ids"], ["FREE"])
        self.assertEqual(self.q.claim("second", 103, **opts), ("FREE", 1))
        self.assertEqual(self.q.pending_review()[0], "HOLD")

    def test_fifo_priority_gap_and_no_claim(self):
        tasks = self.configure(["H300-041", "UX-06-1"])
        self.q.admit(tasks, {t["id"] for t in tasks}, set())
        before = self.db.read_bytes()
        result = self.inspect()
        self.assertEqual(result["eligible_ready_ids"], ["H300-041", "UX-06-1"])
        self.assertTrue(result["generic_precedes_user_workflow"])
        self.assertFalse(result["dispatch_authorized"])
        self.assertFalse(result["task_age_available"])
        self.assertEqual(self.db.read_bytes(), before)

    def test_empty_queue_distinguishes_dependency_and_admission_gap(self):
        self.configure(["A", "B"], {"B": ["A"]})
        result = self.inspect()
        self.assertEqual(result["unadmitted_dependency_ready_ids"], ["A"])
        self.assertEqual(result["unadmitted_dependency_blocked_ids"], ["B"])
        self.assertEqual(result["eligible_ready_ids"], [])

    def test_capacity_and_expiry_are_distinct(self):
        tasks = self.configure(["A", "B"])
        self.q.admit(tasks, {"A", "B"}, set())
        self.q.claim("worker", 100, ttl=10)
        self.assertEqual(self.inspect(105)["ready_block_reasons"], {"author_capacity": 1})
        self.assertEqual(self.inspect(110)["ready_block_reasons"], {"reconciliation_required": 1})
        self.assertEqual(self.inspect(105, 2)["eligible_ready_ids"], ["B"])

    def test_retry_scope_blocks_conflicting_not_unrelated_work(self):
        tasks = self.configure(["A", "B"], same_path=True)
        self.q.admit(tasks, {"A", "B"}, set())
        tid, token = self.q.claim("worker", 100)
        self.q.fail(tid, "worker", token, 101, "fixture", retryable=True, retry_delay=30)
        self.assertEqual(self.inspect(102)["ready_block_reasons"],
                         {"retry_not_due": 1, "path_reserved": 1})
        self.assertEqual(self.inspect(131)["eligible_ready_ids"], ["A", "B"])

    def test_unreviewed_completion_does_not_unlock_dependency(self):
        tasks = self.configure(["A", "B"], {"B": ["A"]})
        # Legacy caller can explicitly admit a dependent using a supplied
        # completion snapshot. Current claim still requires DB review evidence.
        self.q.admit(tasks, {"A", "B"}, {"A"})
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO tasks(id,state) VALUES('A','completed')")
        self.assertEqual(self.inspect()["ready_block_reasons"], {"dependency_review_missing": 1})
        self.assertIsNone(self.q.claim("worker", 100, approved_tasks=tasks,
                                     require_review=True, allow_unrelated_review=True))
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO development_completions(task_id,reviewed_at) VALUES('A',99)")
        # A historical marker without task/attempt-bound review evidence is
        # readable but must not release the dependent.
        self.assertEqual(self.inspect()["ready_block_reasons"], {"dependency_review_missing": 1})
        self.assertIsNone(self.q.claim("worker", 100, approved_tasks=tasks,
                                     require_review=True, allow_unrelated_review=True))

    def test_bound_review_unlocks_dependency_in_diagnostics_and_claim(self):
        tasks = self.configure(["A", "B"], {"B": ["A"]})
        self.q.admit(tasks, {"A", "B"}, {"A"})
        # Admit A separately: the synthetic snapshot only admitted B.
        self.assertEqual(self.q.admit(tasks, {"A"}), ["A"])
        self.assertEqual(self.q.claim("author", 90, approved_tasks=[tasks[0]]), ("A", 1))
        receipt = {"task_id": "A", "lease_token": 1, "publication": "local_only",
                   "commit_sha": "a" * 40, "model": {"model": "author"}}
        self.assertTrue(self.q.finish("A", "author", 1, 91, receipt))
        self.assertEqual(self.inspect()["eligible_ready_ids"], [])
        self.assertTrue(self.q.review_local("A", True, "fixture checked",
                                           commit_sha=receipt["commit_sha"], reviewer="reviewer"))
        self.assertEqual(self.inspect()["eligible_ready_ids"], ["B"])
        self.assertEqual(self.q.claim("worker", 100, approved_tasks=tasks,
                                     require_review=True, allow_unrelated_review=True), ("B", 1))

    def test_revoked_scope_is_not_eligible(self):
        tasks = self.configure(["A", "B"])
        self.q.admit(tasks, {"A", "B"}, set())
        self.configure(["B"])
        result = self.inspect()
        self.assertEqual(result["ready_block_reasons"], {"scope_missing_or_changed": 1})
        self.assertEqual(result["eligible_ready_ids"], ["B"])

    def test_parallel_wave_uses_available_slots_and_preserves_order(self):
        tasks = self.configure(["A", "B", "C"])
        self.q.admit(tasks, {"A", "B", "C"}, set())
        self.assertEqual(self.inspect(slots=2)["parallel_wave_ids"], ["A", "B"])
        self.q.claim("worker", 100, ttl=30)
        result = self.inspect(101, 2)
        self.assertEqual(result["parallel_wave_ids"], ["B"])
        self.assertEqual(result["parallel_wave_capacity"], 1)
        self.assertTrue(result["parallel_wave_advisory_only"])
        self.assertFalse(result["dispatch_authorized"])

    def test_parallel_wave_does_not_select_mutually_conflicting_tasks(self):
        tasks = self.configure(["A", "B", "C"], same_path=True)
        self.q.admit(tasks, {"A", "B", "C"}, set())
        result = self.inspect(slots=3)
        self.assertEqual(result["eligible_ready_ids"], ["A", "B", "C"])
        self.assertEqual(result["parallel_wave_ids"], ["A"])
        self.assertEqual(result["parallel_wave_block_reasons"],
                         {"parallel_path_conflict": 2})

    def test_parallel_wave_accepts_approved_paths_in_manifest_order(self):
        self.configure(["A"])
        manifest = json.loads(self.approval.read_text())
        manifest["approved"][0]["paths"] = [
            "personal-agent/server/z.py", "personal-agent/server/a.py"]
        self.approval.write_text(json.dumps(manifest))
        tasks = _approved_tasks(self.catalog, self.approval)
        self.assertEqual(self.q.admit(tasks, {"A"}, set()), ["A"])
        result = self.inspect(slots=2)
        self.assertEqual(result["eligible_ready_ids"], ["A"])
        self.assertEqual(result["parallel_wave_ids"], ["A"])
        self.assertFalse(result["dispatch_authorized"])

    def test_parallel_wave_refuses_stored_scope_drift(self):
        tasks = self.configure(["A", "B"])
        self.q.admit(tasks, {"A", "B"}, set())
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE tasks SET paths=? WHERE id='A'",
                       (json.dumps(["personal-agent/server/other.py"]),))
        result = self.inspect(slots=2)
        self.assertEqual(result["parallel_wave_ids"], ["B"])
        self.assertEqual(result["parallel_wave_block_reasons"],
                         {"invalid_path_scope": 1})

    def test_parallel_wave_checks_parent_child_and_case_aliases(self):
        from queue_idle_diagnostics import _parallel_plan
        wave, blocked = _parallel_plan(
            ["A", "B", "C", "D"],
            {"A": {"src/a"}, "B": {"src/a/b.py"}, "C": {"src/c.py"},
             "D": {"src/locked/file.py"}},
            {"src/locked"}, capacity=4)
        self.assertEqual(wave, ["A", "C"])
        self.assertEqual(blocked, {"parallel_path_conflict": 2})


    def test_parallel_wave_isolates_malformed_ready_scope(self):
        tasks = self.configure(["A", "B"])
        self.q.admit(tasks, {"A", "B"}, set())
        for bad in ("{", '[true]', '[{}]', 'null'):
            with self.subTest(bad=bad):
                with sqlite3.connect(self.db) as db:
                    db.execute("UPDATE tasks SET paths=? WHERE id='A'", (bad,))
                result = self.inspect(slots=2)
                self.assertEqual(result["parallel_wave_ids"], ["B"])
                self.assertFalse(result["dispatch_authorized"])

    def test_invalid_scope_does_not_inflate_ready_count_or_order(self):
        tasks = self.configure(["H300-041", "UX-06-1", "UX-06-2"])
        self.q.admit(tasks, {t["id"] for t in tasks}, set())
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE tasks SET paths=? WHERE id='H300-041'", ("{",))
            db.execute("UPDATE tasks SET paths=? WHERE id='UX-06-2'",
                       (json.dumps(["personal-agent/server/other.py"]),))
        before = self.db.read_bytes()
        result = self.inspect(slots=3)
        self.assertEqual(result["eligible_ready_ids"], ["UX-06-1"])
        self.assertEqual(result["parallel_wave_ids"], ["UX-06-1"])
        self.assertEqual(result["ready_block_reasons"], {"invalid_path_scope": 2})
        self.assertFalse(result["generic_precedes_user_workflow"])
        self.assertEqual(self.db.read_bytes(), before)

    def test_claim_matches_diagnostics_for_bad_ready_scopes(self):
        bad = ("{", '[{}]', '[]', '["different.py"]', '["../escape"]')
        for index, raw in enumerate(bad):
            with self.subTest(raw=raw):
                tasks = self.configure(["A", "B"])
                q = DurableQueue(self.root / f"ready-{index}")
                self.db = q.path
                q.admit(tasks, {"A", "B"}, now=99)
                with sqlite3.connect(self.db) as db:
                    db.execute("UPDATE tasks SET paths=? WHERE id='A'", (raw,))
                self.assertEqual(self.inspect()["eligible_ready_ids"], ["B"])
                self.assertEqual(q.claim("w1", 100, approved_tasks=tasks), ("B", 1))

    def test_unknown_reserved_scope_blocks_in_both_views(self):
        for phase in ("leased", "retry", "awaiting_review"):
            with self.subTest(phase=phase):
                tasks = self.configure(["A", "B"])
                q = DurableQueue(self.root / phase)
                self.db = q.path
                q.admit(tasks, {"A", "B"}, now=99)
                self.assertEqual(q.claim("w1", 100), ("A", 1))
                if phase == "retry":
                    self.assertTrue(q.fail("A", "w1", 1, 101, "fixture",
                                           retryable=True, retry_delay=60))
                if phase == "awaiting_review":
                    self.assertTrue(q.finish("A", "w1", 1, 101, {
                        "task_id": "A", "lease_token": 1, "commit_sha": "a" * 40}))
                for raw in ('["different.py"]', "{", '[{}]'):
                    with self.subTest(raw=raw), sqlite3.connect(self.db) as db:
                        db.execute("UPDATE tasks SET paths=? WHERE id='A'", (raw,))
                        db.commit()
                        self.assertEqual(self.inspect(102, 2)["eligible_ready_ids"], [])
                        idle = {}
                        self.assertIsNone(q.claim("w2", 102, approved_tasks=tasks,
                                                  require_review=True, allow_unrelated_review=True,
                                                  independent_author_slots=2, idle_details=idle))
                        expected = "retry_path_reserved" if phase == "retry" else "path_reserved"
                        self.assertEqual(idle["idle_reason"], expected)

    def test_corrupt_reserved_scope_blocks_other_work(self):
        tasks = self.configure(["A", "B"])
        self.q.admit(tasks, {"A", "B"}, set())
        self.q.claim("worker", 100, ttl=30)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE tasks SET paths=? WHERE id='A'", ("{",))
        result = self.inspect(101, 2)
        self.assertEqual(result["parallel_wave_ids"], [])
        self.assertEqual(result["ready_block_reasons"], {"path_reserved": 1})


class ApprovalManifestDuplicatesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.catalog = root / "catalog.json"
        self.manifest = root / "approvals.json"
        self.task = {"id": "H300-006", "state": "candidate", "depends_on": []}
        raw = json.dumps({"items": [self.task]}).encode()
        self.catalog.write_bytes(raw)
        self.digest = hashlib.sha256(raw).hexdigest()
        self.scope = {"id": self.task["id"], "approved": True,
                      "paths": ["personal-agent/server/example.py"],
                      "tests": ["test_example.py"]}
        self.queue = Mock()

    def write_manifest(self, *entries):
        self.manifest.write_text(json.dumps({"catalog_sha256": self.digest,
                                             "approved": list(entries)}))

    def test_rejects_identical_duplicate_before_queue_admission(self):
        self.write_manifest(self.scope, self.scope)
        with self.assertRaisesRegex(ValueError, "^duplicate_approved_id$"):
            admit_approved(self.queue, self.catalog, self.manifest)
        self.queue.admit.assert_not_called()

    def test_rejects_conflicting_duplicate_before_queue_admission(self):
        self.write_manifest(self.scope, dict(self.scope, paths=["personal-agent/server/another.py"]))
        with self.assertRaisesRegex(ValueError, "^duplicate_approved_id$"):
            admit_approved(self.queue, self.catalog, self.manifest)
        self.queue.admit.assert_not_called()

    def test_admits_single_approval_with_unchanged_scope(self):
        self.write_manifest(self.scope)
        result = admit_approved(self.queue, self.catalog, self.manifest)
        self.queue.admit.assert_called_once_with(
            [dict(self.task, paths=self.scope["paths"], tests=self.scope["tests"])],
            {self.task["id"]}, count_only_approved=True, stall_relief=True,
            allow_unrelated_review=False,
        )
        self.assertIs(result, self.queue.admit.return_value)


if __name__ == "__main__":
    unittest.main()
