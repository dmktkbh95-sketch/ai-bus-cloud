"""Run one approved task through an injected executor; never execute generated shell."""
from durable_task_queue import DurableQueue

class SafeRetry(Exception):
    """Only for failures known to have occurred before any external effect."""

def run_once(queue: DurableQueue, worker, clock, executor, receipt_validator):
    claim = queue.claim(worker, int(clock()))
    if claim is None:
        return {"state": "idle"}
    task_id, token = claim
    try:
        receipt = executor(task_id, token)
        if receipt_validator(task_id, token, receipt) is not True:
            queue.fail(task_id,worker,token,int(clock()),'invalid_receipt')
            return {"state": "invalid_receipt", "task_id": task_id}
        if not queue.finish(task_id, worker, token, int(clock()), receipt=receipt):
            return {"state": "stale_lease", "task_id": task_id}
        return {"state": "awaiting_review", "task_id": task_id}
    except SafeRetry as exc:
        queue.fail(task_id,worker,token,int(clock()),type(exc).__name__,retryable=True)
        return {"state": "safe_retry", "task_id": task_id}
    except Exception as exc:
        queue.fail(task_id,worker,token,int(clock()),type(exc).__name__)
        return {"state": "review_required", "task_id": task_id, "error_type": type(exc).__name__}
