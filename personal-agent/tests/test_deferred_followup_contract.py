from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from deferred_followup_contract import eligible_followup

class DeferredFollowupContract(unittest.TestCase):
    def test_only_approved_pending_tasks_can_resume(self):
        self.assertIs(eligible_followup(True, "pending", 20, 20), True)
        self.assertIs(eligible_followup(False, "pending", 20, 21), False)
        self.assertIs(eligible_followup(True, "completed", 20, 21), False)

    def test_not_before_deadline_or_with_malformed_time(self):
        self.assertIs(eligible_followup(True, "pending", 20, 19), False)
        self.assertIs(eligible_followup(True, "pending", True, 19), False)
        self.assertIs(eligible_followup(True, "pending", None, 19), False)

    def test_exact_types_before_comparison(self):
        class ForgedState(str):
            def __eq__(self, other):
                raise AssertionError("untrusted equality")
        class ForgedTime(int):
            def __le__(self, other):
                raise AssertionError("untrusted ordering")
        for args in ((1, "pending", 1, 2),
                     (True, ForgedState("pending"), 1, 2),
                     (True, "pending", ForgedTime(1), 2),
                     (True, "pending", 1, ForgedTime(2)),
                     (True, "pending", 1, True),
                     (True, "pending", 1.0, 2)):
            self.assertIs(eligible_followup(*args), False)

    def test_due_boundary_and_exact_state(self):
        for state in ("Pending", " pending", "pending ", None, {}):
            self.assertIs(eligible_followup(True, state, 1, 2), False)
        self.assertIs(eligible_followup(True, "pending", 0, 0), True)
        self.assertIs(eligible_followup(True, "pending", 2, 1), False)
