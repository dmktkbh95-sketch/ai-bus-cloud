import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from usage_admission_contract import usage_allowed


class UsageAdmissionContract(unittest.TestCase):
    def test_exact_limits_and_overruns(self):
        self.assertTrue(usage_allowed(1999, 29999, 1))
        self.assertTrue(usage_allowed(2000, 30000, 0))
        self.assertFalse(usage_allowed(2000, 29000, 1))
        self.assertFalse(usage_allowed(0, 30000, 1))

    def test_unknown_cost_is_not_free(self):
        for call in ((0, 0, -1), (0, 0, None), (0, 0, False), (0, 0, 0.0)):
            with self.subTest(call=call):
                self.assertFalse(usage_allowed(*call))


class UsageAdmissionDefensiveTests(unittest.TestCase):
    def test_exact_bounds_and_zero(self):
        self.assertTrue(usage_allowed(0, 0, 0))
        self.assertTrue(usage_allowed(1999, 29999, 1))
        self.assertTrue(usage_allowed(2000, 30000, 0))
        self.assertFalse(usage_allowed(2000, 29999, 1))
        self.assertFalse(usage_allowed(1999, 30000, 1))
        self.assertFalse(usage_allowed(0, 0, 2001))

    def test_negative_and_oversized(self):
        for bad in (-1, -(10**100), 10**100):
            for index in range(3):
                args = [0, 0, 0]
                args[index] = bad
                self.assertFalse(usage_allowed(*args))

    def test_exact_integer_and_no_coercion(self):
        class Forged(int):
            def __add__(self, other):
                raise AssertionError('untrusted arithmetic')
        for bad in (True, False, 0.0, '0', None, [], Forged(0)):
            for index in range(3):
                args = [0, 0, 0]
                args[index] = bad
                self.assertIs(usage_allowed(*args), False)

    def test_monotonic_boundary_reference(self):
        for day in (0, 1, 1999, 2000, 2001):
            for month in (0, 1, 29999, 30000, 30001):
                for cost in (0, 1, 1999, 2000, 2001):
                    expected = day + cost <= 2000 and month + cost <= 30000
                    self.assertIs(usage_allowed(day, month, cost), expected)
