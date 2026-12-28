"""Connection to the host scheduler and its existing persistent budget gate."""

import re
from dataclasses import dataclass

from budget_ledger import BudgetError, amount


IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,159}")
TASK_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


@dataclass(frozen=True)
class ModelRoute:
    provider: str
    model: str
    max_cost_krw: int


@dataclass(frozen=True)
class ModelOutput:
    files: dict
    provider: str
    model: str
    response_id: str


@dataclass(frozen=True)
class ModelPatchResult:
    files: dict
    evidence: dict


def _identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


class ModelOutputRejected(ValueError):
    """The free provider returned an unusable response before any publication."""


class BudgetedModelPatch:
    """Use a trusted scheduler to select and dispatch one approved task.

    select(task) returns a ModelRoute without dispatching. reserve_free(call_id,
    route) atomically reserves a known free allocation and refuses duplicate
    call IDs across restarts. generate(call_id, route, task, source) performs
    one bounded call with the exact route, without retrying or falling back.
    The paid ledger is the host's shared canonical ledger, not a new DB.
    """

    def __init__(self, scheduler, ledger, *, paid_enabled=False, clock=None):
        self.scheduler = scheduler
        self.ledger = ledger
        self.paid_enabled = paid_enabled
        self.clock = clock

    def __call__(self, task, source, *, attempt=1):
        # Match the durable SQLite fencing-token domain before any scheduler call.
        if type(attempt) is not int or not 1 <= attempt <= 2**63 - 1:
            raise ValueError("invalid_attempt")
        task_id = task.get("id", "")
        if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
            raise ValueError("invalid_task_id")
        if not source or set(source) != set(task.get("paths", ())):
            raise ValueError("model_source_scope_mismatch")

        call_id = f"haru-code:{task_id}"
        route = self.scheduler.select(task)
        if (not isinstance(route, ModelRoute) or not _identifier(route.provider)
                or not _identifier(route.model)):
            raise ValueError("invalid_model_route")
        cost = amount(route.max_cost_krw)
        if not cost and attempt > 1:
            call_id += f":lease-{attempt}"
        if cost:
            if self.paid_enabled is not True or self.ledger is None:
                raise BudgetError("paid_model_not_enabled")
            now = self.clock() if self.clock is not None else None
            self.ledger.reserve(call_id, route.provider, cost, now=now)
        elif self.scheduler.reserve_free(call_id, route) is not True:
            raise BudgetError("free_quota_not_reserved")

        # An exception leaves a paid reservation outstanding. Reconciliation is
        # performed by the existing billing flow, never by a model result.
        result = self.scheduler.generate(call_id, route, task, source)
        if cost:
            self.ledger.uncertain(call_id)
        if (not isinstance(result, ModelOutput) or result.provider != route.provider
                or result.model != route.model or not _identifier(result.response_id)):
            raise ValueError("model_route_mismatch")
        return ModelPatchResult(result.files, {
            "call_id": call_id,
            "provider": route.provider,
            "model": route.model,
            "response_id": result.response_id,
            "reserved_krw": cost,
            "budget_state": "uncertain" if cost else "free_quota_reserved",
        })
