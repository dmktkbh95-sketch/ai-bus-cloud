import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from failure_recovery_contract import retry_reason, should_retry


class FailureRecoveryReasons(unittest.TestCase):
    def test_reason_matches_retry_policy(self):
        cases = [
            ((False, True, 1, 2), "unsafe"),
            ((True, False, 1, 2), "permanent"),
            ((True, True, 2, 2), "exhausted"),
            ((True, True, 1, 2), "retry"),
        ]
        for arguments, reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(retry_reason(*arguments), reason)
                self.assertEqual(bool(should_retry(*arguments)), reason == "retry")

    def test_flags_require_exact_booleans(self):
        for arguments, reason in (
            (("false", True, 0, 2), "unsafe"),
            ((1, True, 0, 2), "unsafe"),
            ((True, "true", 0, 2), "permanent"),
            ((True, 1, 0, 2), "permanent"),
        ):
            with self.subTest(arguments=arguments):
                self.assertEqual(retry_reason(*arguments), reason)
                self.assertIs(should_retry(*arguments), False)

    def test_invalid_and_exhausted_budgets_fail_closed(self):
        for attempts, limit in ((False, 2), (0, True), (0.0, 2), (0, 2.0),
                                ("0", 2), (0, "2"), (None, 2), (0, None),
                                (-1, 2), (0, 0), (2, 2)):
            with self.subTest(attempts=attempts, limit=limit):
                arguments = (True, True, attempts, limit)
                self.assertEqual(retry_reason(*arguments), "exhausted")
                self.assertIs(should_retry(*arguments), False)
        self.assertIs(should_retry(True, True, 0, 2), True)
        self.assertIs(should_retry(True, True, 1, 2), True)
