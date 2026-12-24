"""Synthetic UX-06-3 regressions for ranking, independent of input source."""
import random
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from action_priority_contract import rank_eligible


class ActionPriorityRegression(unittest.TestCase):
    def test_mixed_deadlines_across_input_orders(self):
        urgent_a = {"id": "a", "verified": True, "blocked": False, "seconds_until_due": -4}
        urgent_b = dict(urgent_a, id="b")
        now = dict(urgent_a, id="now", seconds_until_due=0)
        later = dict(urgent_a, id="later", seconds_until_due=10**30)
        unknown = dict(urgent_a, id="unknown", seconds_until_due=None)
        ineligible = [
            dict(urgent_a, id="blocked", blocked=True),
            dict(urgent_a, id="unverified", verified=False),
            dict(urgent_a, id="boolean_deadline", seconds_until_due=False),
        ]
        rows = [urgent_a, urgent_b, now, later, unknown, *ineligible]
        rng = random.Random(42)
        for _ in range(100):
            rng.shuffle(rows)
            before = deepcopy(rows)
            ids = [r["id"] for r in rows if r["id"] in {"a", "b"}]
            self.assertEqual([r["id"] for r in rank_eligible(iter(rows))],
                             [*ids, "now", "later", "unknown"])
            self.assertEqual(rows, before)

    def test_only_explicit_boolean_statuses_are_eligible(self):
        entries = [
            {"verified": 1, "blocked": False},
            {"verified": True, "blocked": 0},
            {"verified": True},
            {"verified": "true", "blocked": False},
            None,
            ["not a mapping"],
        ]
        self.assertEqual(rank_eligible(entries), [])
