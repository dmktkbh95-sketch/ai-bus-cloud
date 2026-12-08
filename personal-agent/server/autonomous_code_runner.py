"""Isolated code task execution using an injected existing AI scheduler.

No model credentials are read here. The caller supplies model_patch via the
existing collab scheduler/budget gate. This module only accepts an approved
task already admitted to DurableQueue. No main merge or deployment.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from durable_worker_adapter import run_once

REPO = "dmktkbh95-sketch/ai-bus-cloud"
SAFE_FILE = re.compile(r"personal-agent/(server|tests)/[A-Za-z0-9_./-]+\.(py|json)\Z")
SAFE_TASK = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")


def command(args, cwd=None, timeout=120):
    return subprocess.run(args, cwd=cwd, text=True, capture_output=True,
                          timeout=timeout, check=True)


def safe_path(name):
    return (isinstance(name, str) and SAFE_FILE.fullmatch(name) is not None
            and all(part not in ("", ".", "..") for part in name.split("/"))
            and not name.startswith("personal-agent/server/data/"))


def test_command(worktree, pattern):
    """Bwrap must supply an offline, read-only filesystem; fail closed."""
    if not re.fullmatch(r"test_[A-Za-z0-9_]+\.py", pattern):
        raise ValueError("invalid_test_pattern")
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
             "/usr/bin/python3", "-m", "unittest", "discover",
             "-s", "personal-agent/tests", "-p", pattern]
    return args


class CodeRunner:
    def __init__(self, queue, repo_root, work_root, evidence_root, model_patch,
                 clock=time.time, base="haru/backlog-300"):
        self.queue, self.repo_root = queue, Path(repo_root).resolve()
        self.work_root, self.evidence_root = Path(work_root).resolve(), Path(evidence_root).resolve()
        self.model_patch, self.clock, self.base = model_patch, clock, base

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

    def execute(self, task_id, token):
        task = self.queue.task(task_id)
        if task is None or not SAFE_TASK.fullmatch(task_id):
            raise ValueError("task_missing")
        paths = task.get("paths", [])
        if not paths or any(not safe_path(p) for p in paths):
            raise ValueError("unreserved_or_unsafe_paths")
        patterns = task.get("tests", [])
        if not patterns:
            raise ValueError("approved_test_required")
        # This check precedes patch generation, calls and Git side effects.
        probe = test_command(self.repo_root, patterns[0])
        command(probe[:probe.index("/usr/bin/python3")] + ["/usr/bin/true"], timeout=10)
        remote = command(["git", "remote", "get-url", "origin"], cwd=self.repo_root).stdout.strip()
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
        command(["git", "worktree", "add", "-b", branch, str(dest), self.base], cwd=self.repo_root)
        evidence = {"task_id": task_id, "lease_token": token, "branch": branch,
                    "status": "worktree_created", "started_at": int(self.clock())}
        self._evidence(task_id, evidence)
        try:
            source = {p: (dest / p).read_text() if (dest / p).is_file() else None for p in paths}
            # The scheduler must enforce its own free-model preference and budget
            # reservation; no provider or API key is accepted from task payload.
            patch = self.model_patch(task, source)
            if not isinstance(patch, dict) or set(patch) != set(paths):
                raise ValueError("patch_paths_mismatch")
            for name, contents in patch.items():
                target = dest / name
                if not isinstance(contents, str) or len(contents.encode()) > 100000:
                    raise ValueError("invalid_patch")
                if target.is_symlink() or not target.resolve().is_relative_to(dest):
                    raise ValueError("unsafe_target")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(contents)
            changed = set(command(["git", "diff", "--name-only"], cwd=dest).stdout.splitlines())
            untracked = set(command(["git", "ls-files", "--others", "--exclude-standard"], cwd=dest).stdout.splitlines())
            if not changed | untracked or (changed | untracked) - set(paths):
                raise ValueError("unexpected_or_empty_changes")
            evidence["status"] = "patch_applied"
            self._evidence(task_id, evidence)
            for pattern in patterns:
                try:
                    result = command(test_command(dest, pattern), timeout=180)
                    output, code = result.stdout + result.stderr, 0
                except subprocess.CalledProcessError as exc:
                    output, code = (exc.stdout or "") + (exc.stderr or ""), exc.returncode
                evidence.setdefault("tests", []).append({
                    "pattern": pattern, "exit_code": code,
                    "log_sha256": hashlib.sha256(output.encode()).hexdigest(),
                    "output_tail": output[-8000:]})
                self._evidence(task_id, evidence)
                if code:
                    raise RuntimeError("tests_failed")
            command(["git", "add", "--", *sorted(paths)], cwd=dest)
            command(["git", "commit", "-m", f"HARU: implement {task_id}"], cwd=dest)
            sha = command(["git", "rev-parse", "HEAD"], cwd=dest).stdout.strip()
            evidence.update(status="committed", commit_sha=sha)
            self._evidence(task_id, evidence)
            command(["git", "push", "-u", "origin", branch], cwd=dest)
            evidence["status"] = "pushed"
            self._evidence(task_id, evidence)
            pr = command(["gh", "pr", "create", "--draft", "--repo", REPO,
                          "--base", self.base, "--head", branch, "--title",
                          f"HARU: {task_id}", "--body",
                          f"Approved task {task_id}; tests executed offline. Independent review required."],
                         cwd=dest).stdout.strip()
            if not re.fullmatch(r"https://github.com/" + re.escape(REPO) + r"/pull/\d+", pr):
                raise RuntimeError("pr_receipt_missing")
            evidence.update(status="awaiting_review", pr_url=pr, finished_at=int(self.clock()))
            self._evidence(task_id, evidence)
            return evidence
        finally:
            # An uncertain GitHub side effect is preserved in the evidence file.
            command(["git", "worktree", "remove", "--force", str(dest)], cwd=self.repo_root)

    def run_once(self, worker):
        def valid(tid, token, receipt):
            return (isinstance(receipt, dict) and receipt.get("task_id") == tid
                    and receipt.get("lease_token") == token
                    and receipt.get("status") == "awaiting_review"
                    and bool(re.fullmatch(r"[a-f0-9]{40}", receipt.get("commit_sha", "")))
                    and bool(re.fullmatch(r"https://github.com/" + re.escape(REPO) +
                                          r"/pull/\d+", receipt.get("pr_url", ""))))
        return run_once(self.queue, worker, self.clock, self.execute, valid)
