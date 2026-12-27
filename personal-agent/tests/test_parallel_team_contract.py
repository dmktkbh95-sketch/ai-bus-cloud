"""The parallel-team contract caps assignments against independent active leases."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from parallel_team_contract import parallel_team_capacity


class ParallelTeamContract(unittest.TestCase):
    def test_never_assigns_more_than_ready_or_available_slots(self):
        self.assertEqual(parallel_team_capacity(4, 1, 9), 3)
        self.assertEqual(parallel_team_capacity(4, 1, 2), 2)
        self.assertEqual(parallel_team_capacity(4, 4, 2), 0)
        self.assertEqual(parallel_team_capacity(4, 5, 2), 0)
        self.assertEqual(parallel_team_capacity(4, 0, 0), 0)

    def test_invalid_counters_fail_closed(self):
        for arguments in ((True, 0, 1), (4, -1, 2), (4, 0, 1.0), ("4", 0, 1)):
            with self.subTest(arguments=arguments):
                self.assertEqual(parallel_team_capacity(*arguments), 0)

    def test_exact_type_guards_before_arithmetic(self):
        class ForgedInt(int):
            def __lt__(self, other):
                raise AssertionError("untrusted ordering")
            def __sub__(self, other):
                raise AssertionError("untrusted subtraction")
        for args in ((ForgedInt(4), 1, 3), (4, ForgedInt(1), 3),
                     (4, 1, ForgedInt(3)), (4, True, 3), (4, 1, False),
                     (4, 1, -1), (None, 1, 3)):
            self.assertEqual(parallel_team_capacity(*args), 0)

    def test_zero_capacity_and_large_integer_counters(self):
        self.assertEqual(parallel_team_capacity(0, 0, 8), 0)
        self.assertEqual(parallel_team_capacity(10**100, 10**100 - 3, 9), 3)
        self.assertEqual(parallel_team_capacity(4, 0, 1), 1)
