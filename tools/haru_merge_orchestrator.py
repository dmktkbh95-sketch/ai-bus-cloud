"""Offline orchestration core. Host must supply authenticated evidence and durable branch lock."""
from dataclasses import dataclass
from haru_throughput_gate import merge_ready

@dataclass(frozen=True)
class Evidence:
    pr: int
    branch: str
    head: str
    base: str
    tested_base: str
    tested_sha: str
    reviewed_sha: str
    tests: int
    ci: bool
    review: bool
    protection: bool
    unresolved: int
    approved: bool
    dependencies: tuple[int, ...] = ()

def on_event(pr, *, fetch, branch_lock, live_base, dependency_merged,
             admission, merge, verify_merge, regression):
    """Callbacks must use existing worker ledger and authenticated GitHub API.
    merge must enforce expected head AND base atomically, or refuse.
    No automatic retry after an ambiguous merge outcome.
    """
    initial = fetch(pr)
    with branch_lock(initial.branch):
        e = fetch(pr)
        if e.pr != pr or e.branch != initial.branch:
            return "blocked_identity"
        if not e.base or e.base != e.tested_base or e.base != live_base(e.branch):
            return "blocked_base"
        if not all(dependency_merged(d) is True for d in e.dependencies):
            return "blocked_dependency"
        if not merge_ready(head=e.head, tested_sha=e.tested_sha,
                           reviewed_sha=e.reviewed_sha, tests_executed=e.tests,
                           ci_passed=e.ci, independent_review=e.review,
                           protection_passed=e.protection,
                           unresolved_threads=e.unresolved, approved=e.approved):
            return "blocked_evidence"
        if admission(e) is not True:
            return "blocked_admission"
        try:
            receipt = merge(e)
            if not receipt or verify_merge(e, receipt) is not True:
                return "reconcile_required"
            if regression(receipt) is not True:
                return "regression_failed"
        except Exception:
            return "reconcile_required"
        return "verified_merge"
