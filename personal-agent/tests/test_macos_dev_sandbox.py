import json
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import macos_dev_sandbox
from autonomous_code_runner import CodeRunner
from budgeted_model_patch import BudgetedModelPatch
from durable_task_queue import DurableQueue
from haru_dev_service import LocalScheduler


class MacSandboxTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "requires macOS")
    def test_generated_code_cannot_escape_test_workspace(self):
        with tempfile.TemporaryDirectory() as temp, socket.socket() as listener:
            root = Path(temp)
            worktree = root / "worktree"
            worktree.mkdir()
            (worktree / "allowed.txt").write_text("fixture")
            (worktree / ".git").write_text("private git metadata")
            unrelated = root / "unrelated.txt"
            unrelated.write_text("outside fixture")
            (worktree / "escape").symlink_to(unrelated)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            script = """
import errno
import os
from pathlib import Path
import json
import socket
import sys

def forbidden(action):
    try:
        action()
    except OSError as exc:
        assert exc.errno in (errno.EPERM, errno.EACCES), exc
    else:
        raise AssertionError("sandbox side effect was permitted")

assert Path("allowed.txt").read_text() == "fixture"
assert "HARU_TEST_CREDENTIAL" not in os.environ
(Path(os.environ["TMPDIR"]) / "scratch.txt").write_text("allowed")
forbidden(lambda: Path("allowed.txt").write_text("denied"))
forbidden(lambda: Path(".git").read_text())
forbidden(lambda: Path("escape").read_text())
forbidden(lambda: Path(sys.argv[1]).read_text())
with socket.socket() as client:
    client.settimeout(1)
    forbidden(lambda: client.connect(("127.0.0.1", int(sys.argv[2]))))
"""
            macos_dev_sandbox._run(worktree, script, (str(unrelated), str(listener.getsockname()[1])))
            self.assertEqual((worktree / "allowed.txt").read_text(), "fixture")

    def test_remote_repository_cannot_use_local_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "remote", "add", "origin", "https://example.invalid/repo.git"],
                           cwd=root, check=True)
            queue = DurableQueue(root / "queue.db")
            task = {"id": "trace", "state": "candidate",
                    "paths": ["personal-agent/server/trace_fixture.py"],
                    "tests": ["test_trace_fixture.py"]}
            queue.admit([task], {task["id"]}, set())
            task_id, token = queue.claim("tester", 100)

            def unused_model(*args):
                self.fail("model invoked for a remote repository")

            runner = CodeRunner(queue, root, root / "work", root / "evidence",
                                unused_model, clock=lambda: 100, local_validation=True)
            with self.assertRaisesRegex(ValueError, "local_validation_requires_disposable_repo"):
                runner.execute(task_id, token, "tester")

    def test_invalid_generated_python_is_rejected_before_running_tests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "-c", "user.name=HARU fixture", "-c",
                            "user.email=fixture@example.invalid", "commit", "-qm", "baseline",
                            "--allow-empty"], cwd=repo, check=True)
            subprocess.run(["git", "update-ref", "refs/remotes/origin/haru/backlog-300", "HEAD"],
                           cwd=repo, check=True)
            name = "personal-agent/server/syntax_fixture.py"
            task = {"id": "syntax-fixture", "state": "candidate", "paths": [name],
                    "tests": ["test_syntax_fixture.py"]}
            queue = DurableQueue(root / "queue.db")
            queue.admit([task], {task["id"]}, set())
            scheduler = LocalScheduler(root / "model.db", ["author"], "reviewer",
                                       transport=lambda *args: json.dumps({name: "def broken(:"}))
            runner = CodeRunner(queue, repo, root / "work", root / "evidence",
                                BudgetedModelPatch(scheduler, None), clock=lambda: 100,
                                local_validation=True)
            with (patch.object(macos_dev_sandbox, "probe"),
                  patch.object(macos_dev_sandbox, "run_tests") as run_tests):
                self.assertEqual(runner.run_once("worker")["state"], "safe_retry")
            run_tests.assert_not_called()
            receipt = json.loads((root / "evidence/syntax-fixture.json").read_text())
            self.assertEqual(receipt["syntax_error"], {"path": name, "line": 1})
