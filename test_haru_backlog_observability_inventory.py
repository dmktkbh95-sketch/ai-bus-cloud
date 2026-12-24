"""Synthetic fixture tests for the three observability inventory tasks."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "personal-agent" / "server"))
from backlog_progress_snapshot import backlog_snapshot, worker_observation, provider_observation
from durable_task_queue import DurableQueue
from canonical_backlog_intake import canonical_tasks

CATALOG = ROOT / "personal-agent" / "backlog"


class ObservabilityInventoryTests(unittest.TestCase):
    def test_queue_denominator_includes_unadmitted_and_excludes_noncanonical(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "queue.db"
            q = DurableQueue(path)
            task = canonical_tasks(CATALOG)["UX-01-1"]
            q.admit([task, {"id": "OTHER", "state": "candidate"}],
                    {task["id"], "OTHER"}, set())
            before = path.read_bytes()
            result = backlog_snapshot(CATALOG, path, now=100)
            self.assertEqual(result["original_tasks"], 372)
            self.assertEqual(result["counts"], {"ready": 1, "not_in_queue": 371})
            self.assertEqual(result["queue_recorded_reviewed"], 0)
            self.assertEqual(path.read_bytes(), before)

    def test_records_require_matching_review_and_completion(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "queue.db"
            q = DurableQueue(path)
            task = canonical_tasks(CATALOG)["UX-01-1"]
            q.admit([task], {task["id"]}, set())
            tid, token = q.claim("worker", 100)
            sha = "a" * 40
            self.assertTrue(q.finish(tid, "worker", token, 101, {
                "commit_sha": sha, "model": {"model": "author"},
                "publication": "local_only"}))
            self.assertTrue(q.review_local(tid, True, "fixture", commit_sha=sha, reviewer="reviewer"))
            with sqlite3.connect(path) as db:
                db.execute("UPDATE development_completions SET reviewed_at=100")
            report = backlog_snapshot(CATALOG, path, now=200)
            self.assertEqual(report["queue_recorded_reviewed"], 1)
            self.assertEqual(report["queue_recorded_last_hour"], 1)
            self.assertFalse(report["independent_reverification_performed"])
            with sqlite3.connect(path) as db:
                db.execute("DELETE FROM development_completions")
            report = backlog_snapshot(CATALOG, path, now=200)
            self.assertEqual(report["queue_recorded_reviewed"], 0)
            self.assertEqual(report["completed_without_matching_record"], 1)

    def test_explicit_receipt_identity_must_match_the_completed_task(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "queue.db"
            q = DurableQueue(path)
            task = canonical_tasks(CATALOG)["UX-01-1"]
            q.admit([task], {task["id"]})
            tid, token = q.claim("worker", 100)
            receipt = {"task_id": tid, "lease_token": token,
                       "commit_sha": "a" * 40, "model": {"model": "author"},
                       "publication": "local_only"}
            self.assertTrue(q.finish(tid, "worker", token, 101, receipt))
            self.assertTrue(q.review_local(tid, True, "fixture",
                                           commit_sha="a" * 40, reviewer="reviewer"))
            with sqlite3.connect(path) as db:
                db.execute("UPDATE development_completions SET reviewed_at=100")
            self.assertEqual(backlog_snapshot(CATALOG, path, now=200)
                             ["queue_recorded_reviewed"], 1)
            variants = [
                {**receipt, "task_id": "UX-02-1"},
                {**receipt, "task_id": None},
                {k: v for k, v in receipt.items() if k != "task_id"},
                {k: v for k, v in receipt.items() if k != "lease_token"},
                {**receipt, "lease_token": True},
                {**receipt, "lease_token": token + 1},
            ]
            for variant in variants:
                with self.subTest(variant=variant):
                    with sqlite3.connect(path) as db:
                        db.execute("UPDATE tasks SET receipt=? WHERE id=?",
                                   (json.dumps(variant), tid))
                    before = path.read_bytes()
                    report = backlog_snapshot(CATALOG, path, now=200)
                    self.assertEqual(report["counts"]["completed"], 1)
                    self.assertEqual(report["queue_recorded_reviewed"], 0)
                    self.assertEqual(report["queue_recorded_last_hour"], 0)
                    self.assertEqual(report["completed_without_matching_record"], 1)
                    self.assertEqual(path.read_bytes(), before)

    def test_missing_database_never_created(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "missing.db"
            with self.assertRaises(FileNotFoundError):
                backlog_snapshot(CATALOG, path, now=100)
            self.assertFalse(path.exists())

    def test_stale_and_future_worker_observations_do_not_claim_liveness(self):
        self.assertEqual(worker_observation({"observed_at": 100}, now=500)["freshness"], "stale")
        self.assertEqual(worker_observation({"observed_at": 501}, now=500)["freshness"], "invalid")
        self.assertFalse(worker_observation({"observed_at": 499}, now=500)["liveness_verified"])
        self.assertEqual(worker_observation(None, now=500)["freshness"], "missing")

    def test_provider_metadata_does_not_authorize_inference_or_leak_keys(self):
        rows = provider_observation(
            {"gemini": True, "groq": "secret-fixture", "ollama": {"reachable": True}},
            {"gemini": {"auth_verified": True, "model_found": True, "key": "secret-fixture"}})
        self.assertTrue(rows["gemini"]["metadata_auth_verified"])
        self.assertTrue(rows["ollama"]["inventory_reachable"])
        self.assertFalse(rows["groq"]["key_present"])
        self.assertTrue(all(not row["dispatch_authorized"] for row in rows.values()))
        self.assertTrue(all(not row["inference_verified"] for row in rows.values()))
        self.assertNotIn("secret-fixture", json.dumps(rows))

if __name__ == "__main__":
    unittest.main()
