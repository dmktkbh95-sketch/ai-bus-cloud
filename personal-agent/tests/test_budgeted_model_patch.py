import datetime as dt
import sys
import tempfile
import unittest
from unittest.mock import Mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from budget_ledger import BudgetError, Ledger, LIMITS, periods
from budgeted_model_patch import BudgetedModelPatch, ModelOutput, ModelRoute


class Scheduler:
    def __init__(self, route, generate=None):
        self.route = route
        self.requests = []
        self.free_reservations = set()
        self.generate_output = generate

    def select(self, task):
        return self.route

    def reserve_free(self, call_id, route):
        if call_id in self.free_reservations:
            return False
        self.free_reservations.add(call_id)
        return True

    def generate(self, call_id, route, task, source):
        self.requests.append(call_id)
        if self.generate_output:
            return self.generate_output(call_id)
        return ModelOutput({path: "new contents" for path in source},
                           route.provider, route.model, "response_123")


class BudgetedModelPatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "budget.db"
        self.ledger = Ledger(self.path)
        self.clock = lambda: dt.datetime(2026, 12, 9, tzinfo=dt.timezone.utc)
        for period in periods(self.clock()):
            self.ledger.seed(period, dict.fromkeys(LIMITS, 0), "billing-fixture")
        self.source = {"personal-agent/server/fixture.py": "old contents"}
        self.task = {"id": "UX-01-2", "paths": list(self.source)}

    def paid_adapter(self, scheduler, ledger=None, **options):
        return BudgetedModelPatch(scheduler, ledger or self.ledger, clock=self.clock, **options)

    def test_invalid_attempt_is_rejected_before_any_scheduler_or_ledger_call(self):
        class ForgedInt(int):
            pass
        for attempt in (True, False, 0, -1, 1.0, 2.0, "1", None, ForgedInt(2), 2**63):
            with self.subTest(attempt=repr(attempt), kind=type(attempt).__name__):
                scheduler = Mock()
                scheduler.select.return_value = ModelRoute("local", "fixture", 0)
                scheduler.reserve_free.return_value = True
                scheduler.generate.return_value = ModelOutput(self.source, "local", "fixture", "fixture")
                ledger = Mock()
                with self.assertRaisesRegex(ValueError, "invalid_attempt"):
                    BudgetedModelPatch(scheduler, ledger)(self.task, self.source, attempt=attempt)
                self.assertEqual(scheduler.mock_calls, [])
                self.assertEqual(ledger.mock_calls, [])

    def test_valid_attempt_binds_free_reservation_and_replay(self):
        scheduler = Scheduler(ModelRoute("local", "fixture", 0))
        first = BudgetedModelPatch(scheduler, None)(self.task, self.source, attempt=1)
        second = BudgetedModelPatch(scheduler, None)(self.task, self.source, attempt=2)
        self.assertEqual(first.evidence["call_id"], "haru-code:UX-01-2")
        self.assertEqual(second.evidence["call_id"], "haru-code:UX-01-2:lease-2")
        with self.assertRaisesRegex(BudgetError, "free_quota_not_reserved"):
            BudgetedModelPatch(scheduler, None)(self.task, self.source, attempt=2)
        self.assertEqual(scheduler.requests, [first.evidence["call_id"], second.evidence["call_id"]])

    def test_paid_is_disabled_by_default_and_negative_route_is_rejected(self):
        for route, paid in ((ModelRoute("openai", "approved", 100), False),
                            (ModelRoute("openai", "approved", -1), True)):
            with self.subTest(route=route):
                scheduler = Scheduler(route)
                with self.assertRaises((BudgetError, ValueError)):
                    self.paid_adapter(scheduler, paid_enabled=paid)(self.task, self.source)
                self.assertEqual(scheduler.requests, [])

    def test_persistent_hold_precedes_call_and_prevents_replay_after_restart(self):
        def generate(call_id):
            status = Ledger(self.path).status(self.clock())
            self.assertEqual(status["day_charged_or_reserved_krw"], 100)
            self.assertEqual(status["unreconciled_or_overrun"], 1)
            return ModelOutput(dict.fromkeys(self.source, "patched"), "openai",
                               "approved", "provider_response")

        scheduler = Scheduler(ModelRoute("openai", "approved", 100), generate)
        result = self.paid_adapter(scheduler, paid_enabled=True)(self.task, self.source)
        self.assertEqual(result.evidence["response_id"], "provider_response")
        self.assertEqual(result.evidence["budget_state"], "uncertain")
        self.ledger.settle(result.evidence["call_id"], 80, "reconciled-fixture")
        second = Scheduler(scheduler.route)
        with self.assertRaisesRegex(BudgetError, "duplicate_call"):
            self.paid_adapter(second, Ledger(self.path), paid_enabled=True)(self.task, self.source)
        self.assertEqual(second.requests, [])

    def test_timeout_retains_hold_and_stops_other_paid_work(self):
        def fail(call_id):
            raise TimeoutError

        scheduler = Scheduler(ModelRoute("openai", "approved", 100), fail)
        adapter = self.paid_adapter(scheduler, paid_enabled=True)
        with self.assertRaises(TimeoutError):
            adapter(self.task, self.source)
        with self.assertRaisesRegex(BudgetError, "unreconciled"):
            adapter(dict(self.task, id="UX-01-3"), self.source)
        self.assertEqual(len(scheduler.requests), 1)

    def test_free_call_requires_quota_reservation_and_matches_route(self):
        scheduler = Scheduler(ModelRoute("ollama", "local-model", 0))
        adapter = BudgetedModelPatch(scheduler, None)
        result = adapter(self.task, self.source)
        self.assertEqual(result.evidence["budget_state"], "free_quota_reserved")
        with self.assertRaisesRegex(BudgetError, "free_quota_not_reserved"):
            adapter(self.task, self.source)
        self.assertEqual(len(scheduler.requests), 1)
        wrong = Scheduler(scheduler.route, lambda _: ModelOutput(
            self.source, "wrong-provider", "local-model", "response"))
        with self.assertRaisesRegex(ValueError, "model_route_mismatch"):
            BudgetedModelPatch(wrong, None)(self.task, self.source)


if __name__ == "__main__":
    unittest.main()
