import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from autonomous_code_loop import _approved_tasks
from autonomous_code_runner import CodeRunner
from development_approval_policy import CATALOGS, POLICY_NAME, atomic_json, refresh, task_digest
from budgeted_model_patch import ModelOutputRejected
from durable_task_queue import DurableQueue
from haru_mac_development import author_slots, integrate_reviewed, mac_ollama_request


class DevelopmentApprovalPolicyTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state = Path(root.name)
        self.policy = self.state / "development-policy.json"
        self.task = {"id": "UX-01-1", "title": "Contract", "text": "Internal data contract",
                     "state": "candidate", "depends_on": []}
        self.scope = {"task_sha256": task_digest(self.task),
                      "paths": ["personal-agent/server/contract.py"],
                      "tests": ["test_contract.py"], "brief": "Implement a pure function."}
        self.write_catalog(self.task)
        atomic_json(self.state / "backlog.json", {"items": []})
        self.write_policy()

    def write_catalog(self, *items):
        atomic_json(self.state / "catalog.json", {"items": list(items)})

    def write_policy(self):
        atomic_json(self.policy, {"policy": POLICY_NAME, "catalogs": list(CATALOGS),
                                  "scopes": {"UX-01-1": self.scope}})

    def test_regenerates_hash_with_only_registered_scopes(self):
        self.write_catalog(self.task, dict(self.task, id="UX-02-1"))
        catalog, approvals, coverage = refresh(self.state, self.policy)
        self.assertEqual(coverage["catalog_tasks"], 2)
        task, = _approved_tasks(catalog, approvals)
        self.assertEqual(task["id"], "UX-01-1")
        self.assertEqual(task["paths"], self.scope["paths"])

    def test_changed_task_meaning_does_not_inherit_approval(self):
        self.write_catalog(dict(self.task, text="Changed operation"))
        catalog, approvals, coverage = refresh(self.state, self.policy)
        self.assertEqual(coverage["changed_or_missing_scopes"], ["UX-01-1"])
        self.assertEqual(_approved_tasks(catalog, approvals), [])

    def test_approval_engine_cannot_approve_its_own_edits(self):
        self.scope["paths"] = ["personal-agent/server/development_approval_policy.py"]
        self.write_policy()
        with self.assertRaisesRegex(ValueError, "unsafe_development_scope"):
            refresh(self.state, self.policy)

    def test_local_review_does_not_accept_own_model_or_git_review(self):
        queue = DurableQueue(self.state / "tasks.db")
        queue.admit([self.task], {"UX-01-1"}, set())
        tid, token = queue.claim("worker", 100)
        sha = "a" * 40
        receipt = {"commit_sha": sha, "publication": "local_only", "model": {"model": "author"}}
        self.assertTrue(queue.finish(tid, "worker", token, 101, receipt))
        self.assertFalse(queue.review_local(tid, True, "audit", commit_sha=sha, reviewer="Author"))
        self.assertFalse(queue.review_local(tid, True, "audit", commit_sha="b" * 40, reviewer="other"))
        self.assertFalse(queue.review(tid, True, "audit", commit_sha=sha, reviewer="other",
                                      pr_url="https://example.invalid/pull/1"))
        self.assertTrue(queue.review_local(tid, True, "audit", commit_sha=sha, reviewer="other"))
        self.assertEqual(queue.completed_ids(), {tid})

    def test_local_model_timeout_before_publication_is_retryable(self):
        messages = [{"role": "user", "content": json.dumps({"source": {"file": None}})}]
        with patch("haru_mac_development.ollama_request", side_effect=TimeoutError):
            with self.assertRaisesRegex(ModelOutputRejected, "mac_local_model_timeout"):
                mac_ollama_request("author", messages, {}, 160, 240)

    def test_cpu_pressure_limits_author_slots(self):
        with patch("haru_mac_development.os.cpu_count", return_value=8):
            with patch("haru_mac_development.os.getloadavg", return_value=(10, 10, 10)):
                self.assertEqual(author_slots(), 1)

    def test_explicit_author_slots_still_fence_occupied_paths(self):
        queue = DurableQueue(self.state / "tasks.db")
        tasks = [
            dict(self.task, id="FIRST", paths=["first.py"]),
            dict(self.task, id="COLLISION", paths=["first.py"]),
            dict(self.task, id="DISJOINT", paths=["other.py"]),
        ]
        queue.admit(tasks, {task["id"] for task in tasks}, set())
        options = {"require_review": True, "allow_unrelated_review": True,
                   "independent_author_slots": 2}
        self.assertEqual(queue.claim("one", 100, **options), ("FIRST", 1))
        self.assertEqual(queue.claim("two", 100, **options), ("DISJOINT", 1))
        self.assertIsNone(queue.claim("three", 100, **options))

    def test_local_integration_advances_branch_only_after_tests(self):
        repo = self.state / "repo"
        repo.mkdir()

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=repo, text=True,
                                           stderr=subprocess.PIPE, timeout=10).strip()

        git("init", "-q")
        git("config", "user.email", "test@example.invalid")
        git("config", "user.name", "HARU fixture")
        git("config", "core.hooksPath", "/dev/null")
        git("commit", "--allow-empty", "-qm", "baseline")
        baseline = git("rev-parse", "HEAD")
        git("update-ref", "refs/remotes/origin/haru/fixture", baseline)
        (repo / "fixture.py").write_text("value = 1\n")
        git("add", "fixture.py")
        git("commit", "-qm", "candidate")
        sha = git("rev-parse", "HEAD")
        task = {**self.task, "tests": ["test_contract.py"]}
        queue = DurableQueue(self.state / "tasks.db")
        with patch("haru_mac_development.macos_dev_sandbox.run_tests",
                   side_effect=subprocess.CalledProcessError(1, "test")):
            with self.assertRaises(subprocess.CalledProcessError):
                integrate_reviewed(queue, repo, task, sha, "haru/fixture")
        self.assertEqual(git("rev-parse", "haru/mac-reviewed"), baseline)
        with patch("haru_mac_development.macos_dev_sandbox.run_tests") as test_run:
            merged = integrate_reviewed(queue, repo, task, sha, "haru/fixture")
        self.assertEqual(test_run.call_args.args[2], "test_contract.py")
        self.assertEqual(git("rev-parse", "haru/mac-reviewed"), merged)
        self.assertEqual(git("rev-parse", merged + "^2"), sha)
        queue.admit([task], {task["id"]}, set())
        tid, token = queue.claim("fixture", 100)
        self.assertTrue(queue.finish(tid, "fixture", token, 101, {
            "commit_sha": sha, "branch": "haru/dev-ux-01-1-1", "publication": "local_only",
            "model": {"model": "author"},
        }))
        self.assertTrue(queue.review_local(tid, True, "audit", commit_sha=sha, reviewer="other"))
        runner = CodeRunner(queue, repo, self.state / "work", self.state / "evidence",
                            None, base="haru/fixture", local_validation=True)
        self.assertEqual(runner._reviewed_base({"depends_on": [tid]}), (merged, "haru/fixture"))
        git("update-ref", "refs/heads/haru/mac-reviewed", baseline, merged)
        with self.assertRaises(subprocess.CalledProcessError):
            runner._reviewed_base({"depends_on": [tid]})
