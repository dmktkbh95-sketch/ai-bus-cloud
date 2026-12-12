"""Bounded retry policy for independent worker ticks; no replay of external effects."""
from dataclasses import dataclass


def known_task_outcome(result):
    """A bounded safe failure can release capacity without completing a task.

    The durable queue still owns the retry deadline, path reservation, lease
    and approval checks. Never fast-track unknown effects or stale leases.
    """
    return (isinstance(result, dict)
            and isinstance(result.get("task_id"), str) and bool(result["task_id"])
            and result.get("state") in ("safe_retry", "failed"))

@dataclass
class TickBackoff:
    minimum: int = 5
    maximum: int = 300
    failures: int = 0

    def delay(self, state):
        if state == "blocked":
            self.failures = min(self.failures + 1, 16)
            return min(self.maximum, self.minimum * 2 ** (self.failures - 1))
        self.failures = 0
        return self.minimum if state in ("completed", "awaiting_review") else 30

    def delay_for_result(self, result):
        """Advance an unrelated task after a known safe outcome, not a replay.

        The existing durable queue still owns each retry deadline, approval,
        lease and publication fence. Malformed outcomes use blocked backoff.
        """
        if not isinstance(result, dict) or not isinstance(result.get("state"), str):
            return self.delay("blocked")
        if known_task_outcome(result):
            self.failures = 0
            return self.minimum
        return self.delay(result["state"])
