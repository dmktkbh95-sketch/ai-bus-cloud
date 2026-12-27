import unittest
from datetime import datetime, timezone
from route_readiness import readiness

NOW = datetime(2026, 12, 13, 1, tzinfo=timezone.utc)


def record(**overrides):
    r = dict(provider="openrouter", model="example:free",
             verified_at="2026-12-13T00:00:00+00:00", expires_at="2026-12-13T02:00:00+00:00",
             remaining_calls=4, hard_free_cap=True, paid_fallback_disabled=True, synthetic_only=True)
    r.update(overrides)
    return r


class ReadinessTests(unittest.TestCase):
    def status(self, **kwargs):
        return readiness([record(**kwargs)], now=NOW)["routes"][0]["status"]

    def test_ready_not_authorized(self):
        r = readiness([record()], now=NOW)
        self.assertEqual(r["routes"][0]["status"], "ready_for_independent_review")
        self.assertIs(r["execution_authorized"], False)

    def test_expired_and_future(self):
        self.assertEqual(self.status(expires_at=NOW.isoformat()), "stale_or_invalid_window")
        self.assertEqual(self.status(verified_at="2026-12-13T01:30:00+00:00"), "stale_or_invalid_window")

    def test_old_evidence(self):
        self.assertEqual(self.status(verified_at="2026-12-11T00:00:00+00:00"), "stale_or_invalid_window")

    def test_policy_flags(self):
        for field in ("hard_free_cap", "paid_fallback_disabled", "synthetic_only"):
            self.assertEqual(self.status(**{field: False}), "unsafe_policy")

    def test_exhausted(self):
        self.assertEqual(self.status(remaining_calls=0), "quota_exhausted")

    def test_bad_values(self):
        for overrides in ({"remaining_calls": True}, {"remaining_calls": -1}, {"hard_free_cap": 1},
                          {"provider": "unknown"}, {"model": "bad model"}, {"verified_at": "2026-12-13"}):
            with self.assertRaises(ValueError):
                readiness([record(**overrides)], now=NOW)

    def test_duplicates(self):
        with self.assertRaises(ValueError):
            readiness([record(), record()], now=NOW)

    def test_empty(self):
        self.assertEqual(readiness([], now=NOW), {"routes": [], "execution_authorized": False})

    def test_naive_clock(self):
        with self.assertRaises(ValueError):
            readiness([], now=NOW.replace(tzinfo=None))


if __name__ == "__main__":
    unittest.main()
