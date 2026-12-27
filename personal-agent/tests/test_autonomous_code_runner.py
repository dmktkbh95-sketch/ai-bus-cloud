import sys
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from autonomous_code_runner import CodeRunner, safe_path, test_command
from durable_task_queue import DurableQueue
from autonomous_code_loop import admit_approved
from budgeted_model_patch import ModelPatchResult


class RunnerTests(unittest.TestCase):
    def test_only_explicit_digest_bound_approvals_enter_queue(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            raw=json.dumps({"items":[{"id":"UX-01-1","state":"candidate"},
                                     {"id":"UX-01-2","state":"candidate","depends_on":["UX-01-1"]}]}).encode()
            (root/"catalog.json").write_bytes(raw)
            approve={"catalog_sha256":hashlib.sha256(raw).hexdigest(),"approved":[
                {"id":"UX-01-1","approved":True,"paths":["personal-agent/server/sample.py"],
                 "tests":["test_autonomous_code_runner.py"]},
                {"id":"UX-01-2","approved":True,"paths":["personal-agent/server/next.py"],
                 "tests":["test_autonomous_code_runner.py"]}]}
            (root/"approved.json").write_text(json.dumps(approve))
            q=DurableQueue(str(root/"queue.db"))
            self.assertEqual(admit_approved(q,root/"catalog.json",root/"approved.json"),["UX-01-1"])
            approve["catalog_sha256"]="0"*64
            (root/"approved.json").write_text(json.dumps(approve))
            with self.assertRaisesRegex(ValueError,"approval_catalog_mismatch"):
                admit_approved(q,root/"catalog.json",root/"approved.json")
    def test_revoked_ready_tasks_do_not_fill_approved_admission_capacity(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            queue = DurableQueue(root / "queue.db")
            revoked = [{"id": f"revoked-{i}", "state": "candidate"} for i in range(50)]
            self.assertEqual(len(queue.admit(revoked, {t["id"] for t in revoked}, set())), 50)
            raw = json.dumps({"items": [{"id": "approved", "state": "candidate"}]}).encode()
            catalog, approvals = root / "catalog.json", root / "approvals.json"
            catalog.write_bytes(raw)
            approvals.write_text(json.dumps({"catalog_sha256": hashlib.sha256(raw).hexdigest(),
                                             "approved": [{"id": "approved", "approved": True,
                                                           "paths": ["personal-agent/server/example.py"],
                                                           "tests": ["test_example.py"]}]}))
            self.assertEqual(admit_approved(queue, catalog, approvals), ["approved"])

    def test_only_reserved_source_and_fixed_tests(self):
        self.assertTrue(safe_path("personal-agent/server/sample.py"))
        for path in ("../.env", "/etc/passwd", "personal-agent/server/data/key.py",
                     "personal-agent/server/../.env", ".github/workflows/ci.yml"):
            self.assertFalse(safe_path(path))
        with (patch("autonomous_code_runner.sys.platform", "linux"),
              patch("autonomous_code_runner.shutil.which", return_value="/usr/bin/bwrap")):
            argv = test_command(Path("/tmp/a"), "test_durable_task_queue.py")
        self.assertIn("--unshare-all", argv)
        self.assertIn("--clearenv", argv)
        self.assertEqual(argv[-3:], ["personal-agent/tests", "-p", "test_durable_task_queue.py"])
        with self.assertRaises(ValueError):
            test_command(Path("/tmp/a"), "../../secret.py")

    def test_missing_test_does_not_call_model(self):
        with tempfile.TemporaryDirectory() as d:
            queue = DurableQueue(str(Path(d)/"tasks.db"))
            queue.admit([{"id":"UX-01-1","state":"candidate",
                          "paths":["personal-agent/server/sample.py"]}],{"UX-01-1"},set())
            calls=[]
            runner=CodeRunner(queue,d,str(Path(d)/"work"),str(Path(d)/"evidence"),
                              lambda *args:calls.append(args),clock=lambda:100)
            result=runner.run_once("dev1")
            self.assertEqual(result["state"],"review_required")
            self.assertEqual(calls,[])
            self.assertIsNone(queue.claim("dev2",101))

    def test_sandbox_test_harness_rejects_an_all_skipped_suite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tests = root / "personal-agent" / "tests"
            tests.mkdir(parents=True)
            (tests / "test_fixture.py").write_text(
                "import unittest\n"
                "class Example(unittest.TestCase):\n"
                "    @unittest.skip('fixture is skipped')\n"
                "    def test_example(self): pass\n"
            )
            with (patch("autonomous_code_runner.sys.platform", "linux"),
              patch("autonomous_code_runner.shutil.which", return_value="/usr/bin/bwrap")):
                argv = test_command(root, "test_fixture.py")
            python_args = argv[argv.index("/usr/bin/python3") + 1:]
            result = subprocess.run([sys.executable, *python_args], cwd=root,
                                    capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HARU_TESTS_EXECUTED=0", result.stderr)

    def run_fixture(self, *, test_log="Ran 1 test in 0.01s\n\nOK\nHARU_TESTS_EXECUTED=1\n",
                    expire=False, with_dependency=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        queue = DurableQueue(str(root / "tasks.db"))
        source = "personal-agent/server/sample.py"
        task = {"id": "UX-01-1", "state": "candidate", "paths": [source],
                "tests": ["test_example.py"]}
        if with_dependency:
            task["depends_on"] = ["PREREQUISITE"]
            queue.admit([dict(task, id="PREREQUISITE", depends_on=[])], {"PREREQUISITE"}, set())
            _, token = queue.claim("prerequisite-worker", 95)
            queue.finish("PREREQUISITE", "prerequisite-worker", token, 96, {
                "commit_sha": "a" * 40,
                "pr_url": "https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/98",
                "branch": "haru/dev-prerequisite-1",
            })
            queue.review("PREREQUISITE", True, "review-fixture", commit_sha="a" * 40,
                         pr_url="https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/98",
                         reviewer="other-reviewer")
        queue.admit([task], {"UX-01-1"}, queue.completed_ids())
        clock = [100]
        calls = []
        sha = "a" * 40
        pr = "https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/99"
        model_receipt = {"call_id": "haru-code:UX-01-1", "response_id": "fixture"}
        runner = CodeRunner(
            queue, root, root / "work", root / "evidence",
            lambda task, files: ModelPatchResult({source: "value = 1\n"}, model_receipt),
            clock=lambda: clock[0])

        def command(args, cwd=None, timeout=120):
            calls.append(args)
            stdout = stderr = ""
            if args[:3] == ["git", "remote", "get-url"]:
                stdout = "https://github.com/dmktkbh95-sketch/ai-bus-cloud.git\n"
            elif args[:3] == ["git", "worktree", "add"]:
                Path(args[-2]).mkdir()
            elif args[0] == "bwrap" and args[-1] != "/usr/bin/true":
                self.assertEqual(cwd, (root / "work" / "haru/dev-ux-01-1-1").resolve())
                stderr = test_log
                if expire:
                    clock[0] = 401
            elif args[:2] == ["git", "ls-files"]:
                stdout = source + "\n"
            elif args[:2] == ["git", "rev-parse"]:
                stdout = sha + "\n"
            elif args[:3] == ["gh", "pr", "create"]:
                stdout = pr + "\n"
            return subprocess.CompletedProcess(args, 0, stdout, stderr)

        with (patch("autonomous_code_runner.sys.platform", "linux"),
              patch("autonomous_code_runner.shutil.which", return_value="/usr/bin/bwrap"),
              patch("autonomous_code_runner.command", side_effect=command)):
            result = runner.run_once("fixture-worker")
        receipt = json.loads((root / "evidence" / "UX-01-1.json").read_text())
        return result, receipt, calls

    def test_model_evidence_is_retained_in_draft_receipt(self):
        result, receipt, calls = self.run_fixture()
        self.assertEqual(result["state"], "awaiting_review")
        self.assertEqual(receipt["model"]["response_id"], "fixture")
        self.assertEqual(receipt["pr_number"], 99)
        self.assertEqual(receipt["tests"][0]["tests_run"], 1)
        push_command = next(args for args in calls if args[:2] == ["git", "push"])
        ref = "refs/heads/" + receipt["branch"]
        self.assertEqual(push_command, ["git", "push", "--no-follow-tags", "--recurse-submodules=no",
                                        "-u", "origin", f"{ref}:{ref}"])
        draft_command = next(args for args in calls if args[:3] == ["gh", "pr", "create"])
        self.assertEqual(draft_command[draft_command.index("--base") + 1], "haru/backlog-300")

    def test_empty_suite_does_not_publish_a_draft(self):
        result, receipt, calls = self.run_fixture(test_log="Ran 0 tests in 0.00s\n\nOK\n")
        self.assertEqual(result["state"], "review_required")
        self.assertEqual(receipt["tests"][0]["tests_run"], 0)
        self.assertFalse(any(args[:2] == ["git", "commit"] for args in calls))

    def test_expired_lease_does_not_commit_or_publish(self):
        result, _, calls = self.run_fixture(expire=True)
        self.assertEqual(result["state"], "stale_lease")
        self.assertFalse(any(args[:2] == ["git", "commit"] for args in calls))
        self.assertFalse(any(args[:2] == ["git", "push"] for args in calls))

    def test_dependent_draft_starts_from_the_reviewed_parent_sha(self):
        result, _, calls = self.run_fixture(with_dependency=True)
        self.assertEqual(result["state"], "awaiting_review")
        worktree_command = next(args for args in calls if args[:3] == ["git", "worktree", "add"])
        self.assertEqual(worktree_command[-1], "a" * 40)
        draft_command = next(args for args in calls if args[:3] == ["gh", "pr", "create"])
        self.assertEqual(draft_command[draft_command.index("--base") + 1],
                         "haru/dev-prerequisite-1")
