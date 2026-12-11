"""Execute one approved, local-only Mac development tick."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from autonomous_code_loop import run_approved_code_task
from autonomous_code_runner import COMMIT_SHA, SAFE_BASE, TEST_HARNESS, command
from budgeted_model_patch import ModelOutputRejected, ModelRoute
from durable_task_queue import DurableQueue
import macos_dev_sandbox
from development_approval_policy import refresh
from haru_dev_service import DevelopmentService, LocalScheduler, ollama_request


class MacScheduler(LocalScheduler):
    def select(self, task):
        call_id = f"haru-code:{task['id']}"
        with closing(sqlite3.connect(self.path)) as db:
            previous = db.execute("SELECT model FROM model_calls WHERE id=?", (call_id,)).fetchone()
        # The queue controls retry permission. A different local model gets one
        # bounded attempt after the primary has already been dispatched.
        brief = task["text"].partition("\nImplementation constraints: ")[2]
        short_contract = bool(brief) and len(brief) <= 200
        models = self.author_models[::-1] if short_contract else self.author_models
        if previous:
            model = next(model for model in models if model != previous[0])
        else:
            model = models[0]
        return ModelRoute("ollama", model, 0)


def mac_ollama_request(model, messages):
    context = json.loads(messages[-1]["content"])
    paths = context.get("source")
    if paths is None:
        schema = {"type": "object", "properties": {"approved": {"type": "boolean"}},
                  "required": ["approved"], "additionalProperties": False}
        token_limit = 48
    else:
        schema = {"type": "object", "properties": {path: {"type": "string"} for path in paths},
                  "required": list(paths), "additionalProperties": False}
        task = context.get("task", {})
        brief = task.get("text", "").partition("\nImplementation constraints: ")[2]
        if brief:
            source = {path: value for path, value in paths.items() if value is not None}
            previous = task.get("prior_test_failure", "")
            messages = [
                {"role": "system", "content": "Write Python only inside the requested JSON value. "
                                              "No explanations, no markdown."},
                {"role": "user", "content": json.dumps({"instructions": brief, "files": list(paths),
                                                        "source": source, "previous_failure": previous})},
            ]
        token_limit = 160 if brief and len(brief) <= 200 else 384
    try:
        return ollama_request(model, messages, response_format=schema, timeout=225,
                              options={"num_ctx": 2048, "num_predict": token_limit,
                                       "num_thread": 3, "temperature": 0})
    except TimeoutError as exc:
        # This is a loopback read-only inference call, before any publication.
        raise ModelOutputRejected("mac_local_model_timeout") from exc


def integrate_reviewed(queue, repo, task, sha, base):
    """Test and atomically advance the isolated Mac development branch."""
    if not SAFE_BASE.fullmatch(base):
        raise ValueError("invalid_local_base")
    target = "refs/heads/haru/mac-reviewed"

    def git(*args):
        return command(["git", *args], cwd=repo, timeout=25).stdout.strip()

    if git("remote"):
        raise ValueError("local_integration_requires_disposable_repo")
    baseline = git("rev-parse", "--verify", f"refs/remotes/origin/{base}")
    try:
        current = git("rev-parse", "--verify", target)
    except subprocess.CalledProcessError:
        current = baseline
        git("update-ref", target, current, "0" * 40)
    if current == sha or not subprocess.run(
        ["git", "merge-base", "--is-ancestor", sha, current], cwd=repo, timeout=15,
        capture_output=True,
    ).returncode:
        return current
    tree = git("merge-tree", "--write-tree", current, sha).splitlines()[0]
    if not COMMIT_SHA.fullmatch(tree):
        raise ValueError("local_integration_tree_invalid")
    merged = git("commit-tree", tree, "-p", current, "-p", sha,
                 "-m", f"HARU: integrate reviewed task {task['id']}")
    patterns = set(task["tests"])
    for task_id in queue.completed_ids():
        patterns.update(queue.task(task_id)["tests"])
    with tempfile.TemporaryDirectory(prefix="haru-reviewed-") as directory:
        worktree = Path(directory) / "source"
        git("worktree", "add", "--detach", str(worktree), merged)
        try:
            for pattern in sorted(patterns):
                macos_dev_sandbox.run_tests(worktree, TEST_HARNESS, pattern)
        finally:
            git("worktree", "remove", "--force", str(worktree))
    git("update-ref", target, merged, current)
    queue.record_event(task["id"], "local_integration",
                       {"reviewed_sha": sha, "integration_sha": merged,
                        "patterns": sorted(patterns), "verified_at": int(time.time())})
    return merged


def review_tick(queue, scheduler, repo, base):
    now = int(time.time())
    pending = queue.pending_review(now)
    if pending is None:
        return None
    task_id, receipt = pending
    try:
        if not isinstance(receipt, dict) or receipt.get("publication") != "local_only":
            raise ValueError("local_review_artifact_required")
        sha = receipt.get("commit_sha", "")
        author = (receipt.get("model") or {}).get("model")
        branch = receipt.get("branch", "")
        if (not COMMIT_SHA.fullmatch(sha) or author not in scheduler.author_models
                or branch != f"haru/dev-{task_id.lower()}-{receipt['lease_token']}"
                or not receipt.get("tests")
                or any(test.get("exit_code") != 0 or not test.get("tests_run")
                       for test in receipt["tests"])):
            raise ValueError("local_review_receipt_invalid")

        def current_head():
            return command(["git", "rev-parse", "--verify", f"refs/heads/{branch}"],
                           cwd=repo, timeout=10).stdout.strip()

        if current_head() != sha:
            raise ValueError("local_review_head_changed")
        task = queue.task(task_id)
        diff = DevelopmentService(queue, scheduler, repo)._diff(sha, task)
        approved, evidence = scheduler.review(task, sha, diff)
        if current_head() != sha:
            raise ValueError("local_review_head_changed")
        integration_sha = integrate_reviewed(queue, repo, task, sha, base) if approved else None
        if not queue.review_local(task_id, approved, evidence, commit_sha=sha,
                                  reviewer=scheduler.review_model):
            raise ValueError("local_review_not_recorded")
        return {"task_id": task_id, "approved": approved, "commit_sha": sha,
                "reviewer": scheduler.review_model, "evidence": evidence,
                "integration_sha": integration_sha}
    except (KeyError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        queue.defer_review(task_id, now, type(exc).__name__)
        return {"task_id": task_id, "state": "review_deferred", "error_type": type(exc).__name__}


def author_slots():
    """Allow more concurrent local tasks only when CPU and memory have headroom."""
    cpus = os.cpu_count() or 1
    try:
        load = os.getloadavg()[0]
        if load >= cpus / 2 or cpus < 8:
            return 1
        physical = int(command(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=3).stdout)
        report = command(["/usr/bin/memory_pressure", "-Q"], timeout=3).stdout
        free = re.search(r"System-wide memory free percentage: (\d+)%", report)
        if not free:
            return 1
        available_gib = physical * int(free.group(1)) / 100 / (1024 ** 3)
        return max(1, min(4, cpus // 4, int(available_gib // 5)))
    except (OSError, ValueError, subprocess.SubprocessError):
        return 1


def tick(repo, state, catalog, approvals, base):
    coverage = {}
    policy = state / "development-policy.json"
    if policy.is_file():
        catalog, approvals, coverage = refresh(state, policy)
    if not approvals.is_file():
        return {"state": "waiting_for_approval_manifest", "local_validation": True}
    state.mkdir(parents=True, exist_ok=True)
    queue = DurableQueue(state / "tasks.db")
    scheduler = MacScheduler(state / "model-calls.db",
                             ["qwen2.5-coder:7b", "qwen2.5:0.5b"], "gemma3:270m",
                             transport=mac_ollama_request)
    slots = author_slots()

    def author_tick(slot):
        return run_approved_code_task(
            queue, catalog, approvals, f"haru-mac-{slot}", scheduler=scheduler, ledger=None,
            repo_root=repo, work_root=state / "work", evidence_root=state / "evidence",
            base=base, allow_unrelated_review=True, local_validation=True,
            independent_author_slots=slots,
        )

    if slots == 1:
        result = author_tick(1)
        if result["state"] == "idle" and policy.is_file():
            review = review_tick(queue, scheduler, repo, base)
            if review is not None:
                result["review"] = review
    else:
        with ThreadPoolExecutor(max_workers=slots + 1) as pool:
            reviewer = pool.submit(review_tick, queue, scheduler, repo, base) if policy.is_file() else None
            results = list(pool.map(author_tick, range(1, slots + 1)))
            result = {"state": "parallel_tick", "authors": results, "review": reviewer.result() if reviewer else None}
    with closing(sqlite3.connect(queue.path)) as db:
        counts = dict(db.execute("SELECT state, COUNT(*) FROM tasks GROUP BY state"))
        integrated_last_hour = db.execute("""
            SELECT COUNT(DISTINCT task_id) FROM events WHERE kind='local_integration'
            AND json_extract(detail, '$.verified_at')>=?
        """, (int(time.time()) - 3600,)).fetchone()[0]
    return {**result, "counts": counts, "integrated_last_hour": integrated_last_hour,
            "local_validation": True, "author_slots": slots, **coverage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "state", "catalog", "approvals"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    result = tick(args.repo, args.state, args.catalog, args.approvals, args.base)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
