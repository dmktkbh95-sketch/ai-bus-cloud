import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from autonomous_code_loop import IndependentReview, record_independent_review, run_approved_code_task
from durable_task_queue import DurableQueue


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.queue = DurableQueue(self.root / "tasks.db")
        self.catalog = self.root / "catalog.json"
        self.approval = self.root / "approval.json"
        self.author = "draft-author"
        self.sha = "b" * 40
        self.pr = "https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/50"
        self.catalog.write_text(json.dumps({"items": [
            {"id": "first", "state": "candidate"},
            {"id": "second", "state": "candidate", "depends_on": ["first"]},
        ]}))
        self.approval.write_text(json.dumps({
            "catalog_sha256": hashlib.sha256(self.catalog.read_bytes()).hexdigest(),
            "approved": [
                {"id": task_id, "approved": True,
                 "paths": ["personal-agent/server/example.py"], "tests": ["test_example.py"]}
                for task_id in ("first", "second")
            ],
        }))

    def test_operator_tick_admits_then_runs_one_worker_with_review_required(self):
        def check_run(worker, *, require_review, approved_tasks):
            self.assertTrue(require_review)
            self.assertEqual(worker, "existing-worker")
            return self.queue.claim(worker, 100, require_review=require_review,
                                    approved_tasks=approved_tasks)

        with patch("autonomous_code_loop.CodeRunner") as runner:
            runner.return_value.run_once.side_effect = check_run
            result = run_approved_code_task(
                self.queue, self.catalog, self.approval, "existing-worker",
                scheduler=object(), ledger=None, repo_root=self.root,
                work_root=self.root / "work", evidence_root=self.root / "evidence")
        self.assertEqual(result[0], "first")
        self.assertIsNone(self.queue.claim("another", 100, require_review=True))

    def test_revoked_ready_task_is_not_claimed_by_the_next_tick(self):
        from autonomous_code_loop import admit_approved

        self.assertEqual(admit_approved(self.queue, self.catalog, self.approval), ["first"])
        manifest = json.loads(self.approval.read_text())
        manifest["approved"] = []
        self.approval.write_text(json.dumps(manifest))

        class UnusedScheduler:
            def select(self, task):
                raise AssertionError("revoked task reached scheduler")

        result = run_approved_code_task(
            self.queue, self.catalog, self.approval, "existing-worker",
            scheduler=UnusedScheduler(), ledger=None, repo_root=self.root,
            work_root=self.root / "work", evidence_root=self.root / "evidence")
        self.assertEqual(result, {"state": "idle"})

    def test_only_independent_review_for_published_artifact_unblocks_next_task(self):
        from autonomous_code_loop import admit_approved

        self.assertEqual(admit_approved(self.queue, self.catalog, self.approval), ["first"])
        task_id, token = self.queue.claim("worker", 100, require_review=True)
        self.queue.finish(task_id, "worker", token, 101, {
            "status": "awaiting_review", "task_id": task_id, "lease_token": token,
            "commit_sha": self.sha, "pr_url": self.pr,
        })
        for sha, reviewer in ((self.sha, self.author.upper()), ("c" * 40, "reviewer")):
            review = IndependentReview(self.pr, sha, self.author, reviewer, True, "review-fixture")
            self.assertFalse(record_independent_review(self.queue, review))
        self.assertEqual(admit_approved(self.queue, self.catalog, self.approval), [])
        review = IndependentReview(self.pr, self.sha, self.author, "reviewer", True, "review-fixture")
        self.assertTrue(record_independent_review(self.queue, review))
        self.assertEqual(admit_approved(self.queue, self.catalog, self.approval), ["second"])
        self.assertEqual(self.queue.claim("worker", 102, require_review=True)[0], "second")


if __name__ == "__main__":
    unittest.main()
