"""Isolated code task execution using an injected existing AI scheduler.

No model credentials are read here. The caller supplies model_patch via the
existing collab scheduler/budget gate. This module only accepts an approved
task already admitted to DurableQueue. No main merge or deployment.
"""
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from budgeted_model_patch import BudgetedModelPatch, ModelOutputRejected, ModelPatchResult
from durable_task_queue import receipt_matches_lease
from durable_worker_adapter import SafeRetry, run_once
import macos_dev_sandbox

REPO = "dmktkbh95-sketch/ai-bus-cloud"
SAFE_FILE = re.compile(r"personal-agent/(server|tests)/[A-Za-z0-9_./-]+\.(py|json)\Z")
SAFE_TASK = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
TEST_PATTERN = re.compile(r"test_[A-Za-z0-9_]+\.py\Z")
SAFE_BASE = re.compile(r"haru/[A-Za-z0-9_-]+\Z")
MAC_REVIEWED_REF = "refs/heads/haru/mac-reviewed"
COMMIT_SHA = re.compile(r"[a-f0-9]{40}\Z")
TEST_HARNESS = """
import sys
import unittest

suite = unittest.defaultTestLoader.discover(sys.argv[2], pattern=sys.argv[4])
result = unittest.TextTestRunner().run(suite)
executed = result.testsRun - len(result.skipped)
print(f"HARU_TESTS_EXECUTED={executed}", file=sys.stderr)
sys.exit(0 if result.wasSuccessful() and executed > 0 else 1)
"""


def command(args, cwd=None, timeout=120):
    return subprocess.run(args, cwd=cwd, text=True, capture_output=True,
                          timeout=timeout, check=True)


def safe_path(name):
    return (isinstance(name, str) and SAFE_FILE.fullmatch(name) is not None
            and all(part not in ("", ".", "..") for part in name.split("/"))
            and not name.startswith("personal-agent/server/data/"))


def _mac_sandbox(worktree, python_args):
    runtime = Path(sys.base_prefix).resolve()
    if not runtime.is_relative_to(Path("/Library/Frameworks/Python.framework/Versions")):
        raise RuntimeError("trusted_macos_python_framework_required")
    python = runtime / "Resources/Python.app/Contents/MacOS/Python"
    sandbox = Path("/usr/bin/sandbox-exec")
    profile = Path(__file__).resolve().parents[1] / "deploy/macos/offline-tests.sb"
    if not (python.is_file() and sandbox.is_file() and profile.is_file()):
        raise RuntimeError("sandbox_unavailable")
    return ["/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "HOME=/var/empty", "TZ=UTC",
            str(sandbox), "-D", f"PYTHON={python}", "-D", f"RUNTIME={runtime}",
            "-D", f"WORKTREE={Path(worktree).resolve()}", "-f", str(profile),
            str(python), "-I", "-S", "-B", *python_args]


def sandbox_probe(worktree, pattern):
    if sys.platform == "darwin":
        probe = """
import errno
import socket
import sys
from pathlib import Path

for operation in (lambda: socket.socket().bind(('127.0.0.1', 0)),
                  lambda: Path(sys.argv[1]).open('r+b').close(),
                  lambda: Path(sys.argv[2]).read_bytes()):
    try:
        operation()
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.EACCES):
            raise
    else:
        raise RuntimeError('sandbox_policy_missing')
"""
        with tempfile.NamedTemporaryFile() as outside:
            if Path(outside.name).resolve().is_relative_to(Path(worktree).resolve()):
                raise RuntimeError("sandbox_probe_outside_path_required")
            # Use an existing file and do not truncate it if the sandbox is broken.
            reference = Path(worktree) / ".git"
            if reference.is_dir():
                reference = reference / "HEAD"
            if not reference.is_file():
                raise RuntimeError("sandbox_probe_checkout_required")
            command(_mac_sandbox(worktree, ["-c", probe, str(reference), outside.name]), timeout=10)
        return
    argv = test_command(worktree, pattern)
    command(argv[:argv.index("/usr/bin/python3")] + ["/usr/bin/true"], timeout=10)


def test_command(worktree, pattern):
    """Require an offline, read-only test sandbox on the current host."""
    if not isinstance(pattern, str) or not TEST_PATTERN.fullmatch(pattern):
        raise ValueError("invalid_test_pattern")
    python_args = ["-c", TEST_HARNESS, "-s", "personal-agent/tests", "-p", pattern]
    if sys.platform == "darwin":
        return _mac_sandbox(worktree, python_args)
    if not shutil.which("bwrap"):
        raise RuntimeError("sandbox_unavailable")
    args = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv"]
    for name in ("/usr", "/bin", "/lib", "/lib64"):
        if Path(name).exists():
            args += ["--ro-bind", name, name]
    args += ["--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
             "--ro-bind", str(worktree), "/work", "--chdir", "/work",
             "--setenv", "HOME", "/tmp", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
             "--setenv", "PATH", "/usr/bin:/bin",
             "/usr/bin/python3", *python_args]
    return args


class CodeRunner:
    def __init__(self, queue, repo_root, work_root, evidence_root, model_patch,
                 clock=time.time, base="haru/backlog-300", *, local_validation=False):
        if not isinstance(base, str) or not SAFE_BASE.fullmatch(base):
            raise ValueError("isolated_base_required")
        self.queue, self.repo_root = queue, Path(repo_root).resolve()
        self.work_root, self.evidence_root = Path(work_root).resolve(), Path(evidence_root).resolve()
        self.model_patch, self.clock, self.base = model_patch, clock, base
        self.local_validation = local_validation

    def _evidence(self, task_id, data):
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        target = self.evidence_root / (task_id + ".json")
        with tempfile.NamedTemporaryFile(mode="w", dir=self.evidence_root,
                                         prefix=task_id + ".", delete=False) as file:
            json.dump(data, file, sort_keys=True)
            file.flush()
            os.fsync(file.fileno())
        os.replace(file.name, target)
        self.queue.record_event(task_id, "evidence", data)

    def _reviewed_base(self, task):
        base_ref = f"refs/remotes/origin/{self.base}"
        predecessors = []
        for task_id in task.get("depends_on", []):
            receipt = self.queue.reviewed_receipt(task_id)
            if not isinstance(receipt, dict):
                raise ValueError("reviewed_predecessor_required")
            if self.local_validation and receipt.get("publication") != "local_only":
                raise ValueError("local_reviewed_predecessor_required")
            sha, branch = receipt.get("commit_sha", ""), receipt.get("branch", "")
            if (not isinstance(sha, str) or not COMMIT_SHA.fullmatch(sha)
                    or not isinstance(branch, str) or not SAFE_BASE.fullmatch(branch)):
                raise ValueError("invalid_predecessor_receipt")
            predecessors.append((sha, branch))
        if self.local_validation:
            if not predecessors:
                return base_ref, self.base
            integrated = command(["git", "rev-parse", "--verify", MAC_REVIEWED_REF],
                                 cwd=self.repo_root).stdout.strip()
            if not COMMIT_SHA.fullmatch(integrated):
                raise ValueError("invalid_local_integration_head")
            for ancestor in [base_ref, *(sha for sha, _ in predecessors)]:
                command(["git", "merge-base", "--is-ancestor", ancestor, integrated], cwd=self.repo_root)
            return integrated, self.base
        if len(predecessors) == 1:
            sha, branch = predecessors[0]
            tracking_ref = f"refs/remotes/origin/{branch}"
            command(["git", "fetch", "--no-tags", "origin",
                     f"refs/heads/{branch}:{tracking_ref}"], cwd=self.repo_root)
            current = command(["git", "rev-parse", "--verify", tracking_ref],
                              cwd=self.repo_root).stdout.strip()
            if current != sha:
                raise ValueError("reviewed_predecessor_changed")
            return sha, branch
        for sha, _ in predecessors:
            command(["git", "merge-base", "--is-ancestor", sha, base_ref], cwd=self.repo_root)
        return base_ref, self.base

    def execute(self, task_id, token, worker):
        def ensure_lease():
            if not self.queue.heartbeat(task_id, worker, token, int(self.clock())):
                raise RuntimeError("execution_lease_expired")

        task = self.queue.task(task_id)
        if task is None or not SAFE_TASK.fullmatch(task_id):
            raise ValueError("task_missing")
        paths = task.get("paths", [])
        if not paths or any(not safe_path(p) for p in paths):
            raise ValueError("unreserved_or_unsafe_paths")
        patterns = task.get("tests", [])
        if not patterns:
            raise ValueError("approved_test_required")
        if any(not isinstance(pattern, str) or not TEST_PATTERN.fullmatch(pattern)
               for pattern in patterns):
            raise ValueError("invalid_test_pattern")
        # Verify isolation before making model calls or creating a worktree.
        if self.local_validation:
            if command(["git", "remote"], cwd=self.repo_root).stdout.strip():
                raise ValueError("local_validation_requires_disposable_repo")
            macos_dev_sandbox.probe(self.repo_root)
        else:
            sandbox_probe(self.repo_root, patterns[0])
            for options in ([], ["--push"]):
                remote = command(["git", "remote", "get-url", *options, "origin"],
                                 cwd=self.repo_root).stdout.strip()
                if remote not in ("https://github.com/" + REPO + ".git",
                                  "https://github.com/" + REPO,
                                  "git@github.com:" + REPO + ".git"):
                    raise RuntimeError("unexpected_git_remote")
        branch = f"haru/dev-{task_id.lower()}-{token}"
        dest = self.work_root / branch
        self.work_root.mkdir(parents=True, exist_ok=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            raise RuntimeError("worktree_already_exists")
        model_task = task
        previous = self.evidence_root / (task_id + ".json")
        if token > 1 and previous.is_file():
            prior = json.loads(previous.read_text())
            failed = [item for item in prior.get("tests", []) if item.get("exit_code")]
            if prior.get("lease_token") == token - 1:
                if failed:
                    model_task = dict(task, prior_test_failure=failed[-1]["output_tail"][-1600:])
                elif prior.get("syntax_error"):
                    model_task = dict(task, prior_test_failure="Previous output was not valid Python. Return executable code only.")
        ensure_lease()
        base_ref, draft_base = self._reviewed_base(task)
        ensure_lease()
        command(["git", "worktree", "add", "-b", branch, str(dest), base_ref],
                cwd=self.repo_root)
        evidence = {"task_id": task_id, "lease_token": token, "branch": branch,
                    "base": draft_base, "status": "worktree_created",
                    "started_at": int(self.clock())}
        self._evidence(task_id, evidence)
        try:
            source = {}
            for name in paths:
                target = dest / name
                if target.is_symlink() or not target.resolve().is_relative_to(dest):
                    raise ValueError("unsafe_target")
                source[name] = target.read_text() if target.is_file() else None
            # The scheduler must enforce its own free-model preference and budget
            # reservation; no provider or API key is accepted from task payload.
            ensure_lease()
            retryable_model = (isinstance(self.model_patch, BudgetedModelPatch)
                               and not self.model_patch.paid_enabled)
            if retryable_model:
                try:
                    patch = self.model_patch(model_task, source, attempt=token)
                except ModelOutputRejected as exc:
                    raise SafeRetry("model_output_rejected") from exc
            else:
                patch = self.model_patch(task, source)
            if isinstance(patch, ModelPatchResult):
                evidence["model"] = patch.evidence
                evidence["status"] = "model_returned"
                self._evidence(task_id, evidence)
                patch = patch.files
            ensure_lease()
            if not isinstance(patch, dict) or set(patch) != set(paths):
                raise ValueError("patch_paths_mismatch")
            for name, contents in patch.items():
                target = dest / name
                if not isinstance(contents, str) or len(contents.encode()) > 100000:
                    raise ValueError("invalid_patch")
                if target.is_symlink() or not target.resolve().is_relative_to(dest):
                    raise ValueError("unsafe_target")
                if self.local_validation and retryable_model and target.suffix == ".py":
                    try:
                        ast.parse(contents, filename=name)
                    except (SyntaxError, ValueError) as exc:
                        evidence["syntax_error"] = {"path": name, "line": getattr(exc, "lineno", None)}
                        self._evidence(task_id, evidence)
                        raise SafeRetry("isolated_model_python_invalid") from exc
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(contents)
            changed = set(command(["git", "diff", "--name-only"], cwd=dest).stdout.splitlines())
            untracked = set(command(["git", "ls-files", "--others", "--exclude-standard"], cwd=dest).stdout.splitlines())
            if not changed | untracked and self.local_validation and retryable_model:
                raise SafeRetry("local_model_generated_no_changes")
            if not changed | untracked or (changed | untracked) - set(paths):
                raise ValueError("unexpected_or_empty_changes")
            evidence["status"] = "patch_applied"
            self._evidence(task_id, evidence)
            for pattern in patterns:
                ensure_lease()
                try:
                    if self.local_validation:
                        result = macos_dev_sandbox.run_tests(dest, TEST_HARNESS, pattern)
                    else:
                        result = command(test_command(dest, pattern), cwd=dest, timeout=180)
                    stdout, stderr, code = result.stdout, result.stderr, 0
                except subprocess.CalledProcessError as exc:
                    stdout, stderr, code = exc.stdout or "", exc.stderr or "", exc.returncode
                output = stdout + stderr
                counts = re.findall(r"^HARU_TESTS_EXECUTED=(\d+)$", stderr, re.MULTILINE)
                tests_run = int(counts[-1]) if counts else 0
                evidence.setdefault("tests", []).append({
                    "pattern": pattern, "exit_code": code, "tests_run": tests_run,
                    "log_sha256": hashlib.sha256(output.encode()).hexdigest(),
                    "output_tail": output[-8000:]})
                self._evidence(task_id, evidence)
                if code:
                    if retryable_model:
                        raise SafeRetry("isolated_tests_failed")
                    raise RuntimeError("tests_failed")
                if not tests_run:
                    raise RuntimeError("no_tests_executed")
            ensure_lease()
            command(["git", "add", "--", *sorted(paths)], cwd=dest)
            command(["git", "commit", "-m", f"HARU: implement {task_id}"], cwd=dest)
            sha = command(["git", "rev-parse", "HEAD"], cwd=dest).stdout.strip()
            evidence.update(status="committed", commit_sha=sha)
            self._evidence(task_id, evidence)
            ensure_lease()
            if self.local_validation:
                evidence.update(status="awaiting_review", publication="local_only",
                                finished_at=int(self.clock()))
                self._evidence(task_id, evidence)
                return evidence
            if not self.queue.mark_publication_scope(task_id, worker, token, int(self.clock()), branch):
                raise RuntimeError("publication_scope_not_fenced")
            ref = f"refs/heads/{branch}"
            command(["git", "push", "--no-follow-tags", "--recurse-submodules=no",
                     "-u", "origin", f"{ref}:{ref}"], cwd=dest)
            evidence["status"] = "pushed"
            self._evidence(task_id, evidence)
            ensure_lease()
            pr = command(["gh", "pr", "create", "--draft", "--repo", REPO,
                          "--base", draft_base, "--head", branch, "--title",
                          f"HARU: {task_id}", "--body",
                          f"Approved task {task_id}; tests executed offline. Independent review required."],
                         cwd=dest).stdout.strip()
            if not re.fullmatch(r"https://github.com/" + re.escape(REPO) + r"/pull/\d+", pr):
                raise RuntimeError("pr_receipt_missing")
            evidence.update(status="awaiting_review", pr_url=pr,
                            pr_number=int(pr.rsplit("/", 1)[1]), finished_at=int(self.clock()))
            self._evidence(task_id, evidence)
            return evidence
        finally:
            # An uncertain GitHub side effect is preserved in the evidence file.
            command(["git", "worktree", "remove", "--force", str(dest)], cwd=self.repo_root)

    def run_once(self, worker, *, require_review=False, approved_tasks=None,
                 allow_unrelated_review=False, independent_author_slots=1,
                 include_idle_reason=False):
        def valid(tid, token, receipt):
            if not receipt_matches_lease(receipt, tid, token):
                return False
            commit = receipt.get("commit_sha")
            if (receipt.get("status") != "awaiting_review" or not isinstance(commit, str)
                    or not COMMIT_SHA.fullmatch(commit)):
                return False
            if self.local_validation:
                return receipt.get("publication") == "local_only" and "pr_url" not in receipt
            pr_url = receipt.get("pr_url")
            return (receipt.get("publication") != "local_only" and isinstance(pr_url, str)
                    and bool(re.fullmatch(r"https://github.com/" + re.escape(REPO) +
                                          r"/pull/\d+", pr_url)))
        return run_once(self.queue, worker, self.clock,
                        lambda task_id, token: self.execute(task_id, token, worker), valid,
                        require_review=require_review, approved_tasks=approved_tasks,
                        allow_unrelated_review=allow_unrelated_review,
                        independent_author_slots=independent_author_slots,
                        **({"include_idle_reason": True} if include_idle_reason else {}))
