"""Run one approved task through an injected executor; never execute generated shell."""
from durable_task_queue import DurableQueue

class SafeRetry(Exception):
    """Only for failures known to have occurred before any external effect."""

def run_once(queue: DurableQueue, worker, clock, executor, receipt_validator, *,
             require_review=False, approved_tasks=None, allow_unrelated_review=False,
             independent_author_slots=1):
    claim = queue.claim(worker, int(clock()), require_review=require_review,
                        approved_tasks=approved_tasks, allow_unrelated_review=allow_unrelated_review,
                        independent_author_slots=independent_author_slots)
    if claim is None:
        return {"state": "idle"}
    task_id, token = claim
    stale = {"state": "stale_lease", "task_id": task_id}
    try:
        receipt = executor(task_id, token)
        if receipt_validator(task_id, token, receipt) is not True:
            if not queue.fail(task_id, worker, token, int(clock()), 'invalid_receipt'):
                return stale
            return {"state": "invalid_receipt", "task_id": task_id}
        if not queue.finish(task_id, worker, token, int(clock()), receipt=receipt):
            return stale
        return {"state": "awaiting_review", "task_id": task_id}
    except SafeRetry as exc:
        outcome = queue.fail(task_id, worker, token, int(clock()), str(exc),
                             retryable=True, retry_delay=30, return_state=True)
        if not outcome:
            return stale
        return {"state": "safe_retry" if outcome == "ready" else outcome, "task_id": task_id}
    except Exception as exc:
        if not queue.fail(task_id, worker, token, int(clock()), type(exc).__name__):
            return stale
        return {"state": "review_required", "task_id": task_id, "error_type": type(exc).__name__}
