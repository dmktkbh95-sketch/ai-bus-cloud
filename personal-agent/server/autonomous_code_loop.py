"""Refill approved development tasks and run two isolated code workers.

Supply model_patch from the existing collab scheduler with its budget ledger.
The approval manifest is an explicit operator-controlled input, never model output.
"""
import hashlib
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from autonomous_code_runner import CodeRunner, TEST_PATTERN, safe_path
from budgeted_model_patch import BudgetedModelPatch
from haru_tick_backoff import known_task_outcome


@dataclass(frozen=True)
class IndependentReview:
    pr_url: str
    commit_sha: str
    author: str
    reviewer: str
    approved: bool
    evidence: str


def record_independent_review(queue, review, *, task_id=None):
    """Record a review authenticated by the host for the current PR HEAD.

    The host must authorize the reviewer and obtain the author and current HEAD
    from GitHub. Never construct this object from task or model output.
    """
    if (not isinstance(review, IndependentReview) or type(review.approved) is not bool
            or not isinstance(review.author, str) or not review.author.strip()
            or not isinstance(review.reviewer, str) or not review.reviewer.strip()
            or review.author.strip().casefold() == review.reviewer.strip().casefold()):
        return False
    if task_id is None:
        pending = queue.pending_review()
        if pending is None:
            return False
        task_id, _ = pending
    return queue.review(task_id, review.approved, review.evidence,
                        commit_sha=review.commit_sha, pr_url=review.pr_url,
                        reviewer=review.reviewer)


def _approved_tasks(catalog_path, approval_path):
    raw = Path(catalog_path).read_bytes()
    catalog = json.loads(raw)
    approval = json.loads(Path(approval_path).read_text())
    digest = hashlib.sha256(raw).hexdigest()
    if approval.get("catalog_sha256") != digest or not isinstance(approval.get("approved"), list):
        raise ValueError("approval_catalog_mismatch")
    catalog_items = catalog.get("items", [])
    by_id = {item["id"]: item for item in catalog_items}
    if len(by_id) != len(catalog_items):
        raise ValueError("duplicate_catalog_ids")
    tasks = []
    seen_ids = set()
    for entry in approval["approved"]:
        ident = entry.get("id")
        if entry.get("approved") is not True or ident not in by_id:
            raise ValueError("unapproved_or_unknown_task")
        if ident in seen_ids:
            raise ValueError("duplicate_approved_id")
        seen_ids.add(ident)
        paths, tests = entry.get("paths"), entry.get("tests")
        if (not isinstance(paths, list) or not paths or any(not safe_path(p) for p in paths)
                or not isinstance(tests, list) or not tests
                or any(not isinstance(t, str) or not TEST_PATTERN.fullmatch(t)
                       for t in tests)):
            raise ValueError("invalid_approval_scope")
        task = dict(by_id[ident])
        task.update(paths=paths, tests=tests)
        tasks.append(task)
    return tasks


def _admit_tasks(queue, tasks, *, allow_unrelated_review=False):
    return queue.admit(tasks, {task["id"] for task in tasks},
                       count_only_approved=True, stall_relief=True,
                       allow_unrelated_review=allow_unrelated_review)


def admit_approved(queue, catalog_path, approval_path):
    return _admit_tasks(queue, _approved_tasks(catalog_path, approval_path))


def run_approved_code_task(queue, catalog_path, approval_path, worker, *,
                           scheduler, ledger, repo_root, work_root, evidence_root,
                           paid_enabled=False, base="haru/backlog-300", allow_unrelated_review=False,
                           prepare_author=None, local_validation=False, independent_author_slots=1,
                           include_idle_reason=False):
    """Run one worker tick using host-owned, trusted adapters."""
    runner = CodeRunner(queue, repo_root, work_root, evidence_root,
                        BudgetedModelPatch(scheduler, ledger, paid_enabled=paid_enabled),
                        base=base, local_validation=local_validation)
    tasks = _approved_tasks(catalog_path, approval_path)
    if tasks and prepare_author is not None:
        prepare_author()
    _admit_tasks(queue, tasks, allow_unrelated_review=allow_unrelated_review)
    idle_options = {"include_idle_reason": True} if include_idle_reason else {}
    if allow_unrelated_review:
        return runner.run_once(worker, require_review=True, approved_tasks=tasks,
                               allow_unrelated_review=True,
                               independent_author_slots=independent_author_slots, **idle_options)
    return runner.run_once(worker, require_review=True, approved_tasks=tasks, **idle_options)


def run_forever(queue, catalog_path, approval_path, runner_factory, stop=None, idle_seconds=5):
    """A caller-owned service runs this; model_patch must be budget gated."""
    stop = stop or threading.Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        while not stop.is_set():
            tasks = _approved_tasks(catalog_path, approval_path)
            _admit_tasks(queue, tasks, allow_unrelated_review=True)
            # Bind every claim to the current digest-checked approval snapshot.
            # Previously admitted but revoked tasks cannot be executed.
            # An independent review worker must still complete each candidate.
            def author_tick(worker):
                # Factory construction can fail too; keep it within the worker boundary.
                try:
                    result = runner_factory().run_once(
                        worker, require_review=True, approved_tasks=tasks,
                        allow_unrelated_review=True, independent_author_slots=2)
                    if not isinstance(result, dict) or not isinstance(result.get("state"), str):
                        raise ValueError("invalid_worker_result")
                    return result
                except Exception as exc:
                    # Existing queue leases and recovery own task reconciliation.
                    # Never replay a model call or mutate task state from this handler.
                    logging.getLogger(__name__).warning(
                        "author_tick_failed worker=%s error_type=%s", worker, type(exc).__name__)
                    return {"state": "worker_error"}

            futures = [pool.submit(author_tick, f"code-worker-{i}") for i in (1, 2)]
            results = [f.result() for f in futures]
            if (any(r["state"] == "worker_error" for r in results)
                    or not any(r["state"] == "awaiting_review" or known_task_outcome(r)
                               for r in results)):
                stop.wait(idle_seconds)
