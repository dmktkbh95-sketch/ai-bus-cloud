"""Offline progress evidence and queue indexing regressions."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "personal-agent" / "server"))
from backlog_progress_snapshot import backlog_snapshot
from canonical_backlog_intake import canonical_tasks
from durable_task_queue import DurableQueue
from development_approval_policy import PROTECTED_FILENAMES

CATALOG = ROOT / "personal-agent" / "backlog"


class ProgressEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "tasks.db"
        self.q = DurableQueue(self.path)
        self.task = canonical_tasks(CATALOG)["UX-01-1"]

    def complete(self, task, **extra):
        self.q.admit([task], {task["id"]}, set())
        tid, token = self.q.claim("worker", 100)
        self.assertTrue(self.q.finish(tid, "worker", token, 101, {
            "commit_sha": "a"*40, "model": {"model": "author"},
            "publication": "local_only", **extra}))
        self.assertTrue(self.q.review_local(tid, True, "fixture", commit_sha="a"*40,
                                           reviewer="reviewer"))
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE development_completions SET reviewed_at=100")

    def report(self, **kwargs):
        return backlog_snapshot(CATALOG, self.path, now=200, **kwargs)

    def test_indexes_exist_and_migration_is_idempotent(self):
        DurableQueue(self.path)
        with sqlite3.connect(self.path) as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertTrue({"tasks_state_idx", "events_kind_task_seq_idx",
                         "completions_reviewed_at_idx"} <= names)

    def test_same_id_changed_definition_is_not_recorded_canonical_work(self):
        self.complete({**self.task, "text": "changed fixture"})
        report = self.report()
        self.assertEqual(report["completed_definition_mismatch"], 1)
        self.assertEqual(report["queue_recorded_reviewed"], 0)

    def test_wrong_attempt_and_latest_conflicting_receipt_fail_closed(self):
        self.complete(self.task)
        self.assertEqual(self.report()["queue_recorded_reviewed"], 1)
        with sqlite3.connect(self.path) as db:
            raw = db.execute("SELECT detail FROM events WHERE kind='independent_review'").fetchone()[0]
        detail = json.loads(raw)
        detail["lease_token"] = 999
        self.q.record_event(self.task["id"], "independent_review", detail)
        self.assertEqual(self.report()["queue_recorded_reviewed"], 0)

    def test_scope_bound_brief_is_matched_to_exact_current_manifest(self):
        task = {**self.task, "text": self.task["text"] + "\nImplementation constraints: fixture"}
        paths = ["personal-agent/server/fixture.py"]
        tests = ["test_fixture.py"]
        self.complete({**task, "paths": paths, "tests": tests})
        raw = json.dumps({"items": [task]}).encode()
        catalog, approval = self.root/"catalog.json", self.root/"approval.json"
        catalog.write_bytes(raw)
        approval.write_text(json.dumps({"catalog_sha256": hashlib.sha256(raw).hexdigest(),
            "approved": [{"id": task["id"], "approved": True, "paths": paths, "tests": tests}]}))
        self.assertEqual(self.report()["queue_recorded_reviewed"], 0)
        report = self.report(dispatch_catalog=catalog, approvals=approval)
        self.assertEqual(report["queue_recorded_reviewed"], 1)
        self.assertEqual(report["queue_recorded_scope_matched"], 1)
        self.assertFalse(report["independent_reverification_performed"])

    def test_approval_inputs_must_be_paired(self):
        with self.assertRaises(ValueError):
            self.report(dispatch_catalog=self.root/"catalog.json")

    def test_new_persistent_lane_is_protected(self):
        self.assertIn("local_review_lane.py", PROTECTED_FILENAMES)


if __name__ == "__main__":
    unittest.main()
