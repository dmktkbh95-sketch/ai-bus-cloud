import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from failure_recovery_contract import http_recovery_reason


class HttpRecovery(unittest.TestCase):
    def test_failure_codes(self):
        for status in range(400, 600):
            expected = "permanent"
            if status in (402, 408, 429, 504):
                expected = "quarantine"
            elif status in (502, 503):
                expected = "retry"
            with self.subTest(status=status):
                self.assertEqual(http_recovery_reason(
                    status, idempotent=True, attempts=1, limit=2), expected)

    def test_timeout_overrides_status(self):
        for status in (None, 502, 503):
            self.assertEqual(http_recovery_reason(
                status, timed_out=True, idempotent=True, attempts=0, limit=2),
                "quarantine")

    def test_invalid_input(self):
        for code, flag in ((None, False), (200, False), (600, False),
                           ("503", False), (502.0, False), (503, 0)):
            self.assertEqual(http_recovery_reason(
                code, timed_out=flag, idempotent=True, attempts=0, limit=2),
                "unknown")

    def test_transient_still_requires_safe_action_and_budget(self):
        for code in (502, 503):
            for safe, used, reason in ((False, 0, "unsafe"), (1, 0, "unsafe"),
                                       (True, 2, "exhausted"), (True, False, "exhausted")):
                self.assertEqual(http_recovery_reason(
                    code, idempotent=safe, attempts=used, limit=2), reason)


if __name__ == "__main__":
    unittest.main()
