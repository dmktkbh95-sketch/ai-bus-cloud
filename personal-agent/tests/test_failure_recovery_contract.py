import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from failure_recovery_contract import should_retry


class FailureRecoveryContract(unittest.TestCase):
    def test_only_idempotent_transient_failures_can_retry(self):
        self.assertTrue(should_retry(True, True, 1, 2))
        self.assertFalse(should_retry(False, True, 1, 2))
        self.assertFalse(should_retry(True, False, 1, 2))

    def test_retry_budget_is_bounded(self):
        self.assertFalse(should_retry(True, True, 2, 2))
        self.assertFalse(should_retry(True, True, -1, 2))
