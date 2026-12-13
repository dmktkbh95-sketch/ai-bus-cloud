import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from action_priority_contract import priority_key


class ActionPriorityContract(unittest.TestCase):
    def test_verified_actions_sort_before_unverified(self):
        self.assertLess(priority_key(True, 100), priority_key(False, -10))

    def test_sooner_deadline_sorts_first_at_equal_verification(self):
        self.assertLess(priority_key(True, -5), priority_key(True, 0))
        self.assertEqual(priority_key(False, 12), (True, 12))

    def test_known_deadline_precedes_unknown(self):
        self.assertLess(priority_key(True, 600), priority_key(True, None))

    def test_rank_excludes_blocked_and_unverified_and_preserves_ties(self):
        from action_priority_contract import rank_eligible
        first = {"verified": True, "blocked": False, "seconds_until_due": 5}
        second = dict(first, id="second")
        unknown = dict(first, seconds_until_due=None)
        blocked = dict(first, blocked=True, seconds_until_due=-100)
        unverified = dict(first, verified=False, seconds_until_due=-200)
        malformed = dict(first, seconds_until_due=True)
        self.assertEqual(rank_eligible([unknown, blocked, first, unverified, second, malformed]),
                         [first, second, unknown])
        self.assertIsNone(unknown["seconds_until_due"])
