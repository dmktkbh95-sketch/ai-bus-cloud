"""Standalone admission policy; no network, deployment or side effects."""
from dataclasses import dataclass
from typing import FrozenSet

WEIGHTS = {"integration": 45, "review": 30, "staging": 20, "feature": 5}

@dataclass(frozen=True)
class Job:
    task_id: str
    category: str
    files: FrozenSet[str]
    dependencies: FrozenSet[str]
    reserved_krw: int | None

def admit(job: Job, *, active_ids, active_files, completed_ids,
          daily_spent, monthly_spent, outstanding_reserved,
          ledger_verified, available_slots):
    if ledger_verified is not True or type(available_slots) is not int or available_slots <= 0:
        return False
    amounts = (daily_spent, monthly_spent, outstanding_reserved, job.reserved_krw)
    if any(type(v) is not int or v < 0 for v in amounts):
        return False
    if job.category not in WEIGHTS or not job.task_id or not job.files:
        return False
    if job.task_id in active_ids or job.task_id in completed_ids:
        return False
    if job.files & active_files or not job.dependencies <= completed_ids:
        return False
    return (daily_spent + outstanding_reserved + job.reserved_krw <= 2000
            and monthly_spent + outstanding_reserved + job.reserved_krw <= 30000)

def merge_ready(*, head, tested_sha, reviewed_sha, tests_executed,
                ci_passed, independent_review, protection_passed,
                unresolved_threads, approved):
    return bool(head and head == tested_sha == reviewed_sha
                and type(tests_executed) is int and tests_executed > 0
                and ci_passed is True and independent_review is True
                and protection_passed is True and approved is True
                and type(unresolved_threads) is int and unresolved_threads == 0)
