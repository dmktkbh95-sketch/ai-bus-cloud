"""Synthetic UX-11 tests; no live calendar, credentials or external actions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from calendar_candidate import event_identity, preview_event


class CalendarCandidateTests(unittest.TestCase):
    def event(self, **kwargs):
        return dict({"account_scope": "account-a", "calendar_id": "cal-a",
                     "title": "  주간 Meeting ", "start": "2026-12-12T10:00:00+09:00",
                     "end": "2026-12-12T11:00:00+09:00", "user_confirmed": True}, **kwargs)

    def receipt(self, **kwargs):
        return dict(self.event(), **{"state": "confirmed", "verified": True, **kwargs})

    def test_timezone_and_title_normalization(self):
        other = self.event(title="주간 meeting", start="2026-12-12T01:00:00Z",
                           end="2026-12-12T02:00:00+00:00")
        self.assertEqual(event_identity(self.event()), event_identity(other))

    def test_distinct_scope_and_duration(self):
        for change in ({"account_scope": "account-b"}, {"calendar_id": "cal-b"},
                       {"end": "2026-12-12T12:00:00+09:00"}):
            self.assertNotEqual(event_identity(self.event()), event_identity(self.event(**change)))

    def test_explicit_confirmation_required(self):
        self.assertEqual(preview_event(self.event(user_confirmed="yes"), [],
                                        inventory_complete=True)["state"], "confirmation_required")

    def test_missing_inventory_is_unknown(self):
        self.assertEqual(preview_event(self.event(), [])["state"], "inventory_unknown")

    def test_duplicate_and_uncertain_attempt_block(self):
        for state in ("planned", "submitted", "unknown", "confirmed"):
            result = preview_event(self.event(), [self.receipt(state=state)],
                                   inventory_complete=True)
            self.assertEqual(result["state"], "duplicate_or_pending")
            self.assertIs(result["write_authorized"], False)

    def test_failure_requires_reconciliation(self):
        self.assertEqual(preview_event(self.event(), [self.receipt(state="failed")],
                                        inventory_complete=True)["state"], "reconciliation_required")

    def test_unverified_inventory_blocks(self):
        self.assertEqual(preview_event(self.event(), [self.receipt(verified=False)],
                                        inventory_complete=True)["state"], "inventory_unknown")

    def test_other_calendar_does_not_duplicate(self):
        result = preview_event(self.event(), [self.receipt(calendar_id="cal-b")],
                               inventory_complete=True)
        self.assertEqual(result["state"], "candidate")
        self.assertIs(result["write_authorized"], False)

    def test_invalid_times_and_unsupported_types(self):
        for change in ({"start": "2026-12-12T10:00:00"},
                       {"end": "2026-12-12T09:00:00+09:00"},
                       {"all_day": True}, {"recurrence": "weekly"}):
            with self.assertRaises(ValueError):
                event_identity(self.event(**change))

    def all_day_event(self, **kwargs):
        return self.event(**{"all_day": True, "start": "2026-12-12",
                             "end": "2026-12-13", **kwargs})

    def test_all_day_date_range_and_duplicate(self):
        event = self.all_day_event()
        row = {**event, "title": "주간 meeting", "state": "confirmed", "verified": True}
        self.assertEqual(event_identity(event), event_identity(row))
        self.assertEqual(preview_event(event, [row], inventory_complete=True),
                         {"state": "duplicate_or_pending", "identity": event_identity(event),
                          "write_authorized": False})
        self.assertNotEqual(event_identity(event),
                            event_identity(self.all_day_event(end="2026-12-14")))

    def test_all_day_and_timed_inventory_remain_distinct(self):
        day = self.all_day_event()
        timed = self.receipt(start="2026-12-12T00:00:00+00:00",
                             end="2026-12-13T00:00:00+00:00")
        self.assertNotEqual(event_identity(day), event_identity(timed))
        self.assertEqual(preview_event(day, [timed], inventory_complete=True)["state"], "candidate")
        row = {**day, "state": "confirmed", "verified": True}
        self.assertEqual(preview_event(timed, [row], inventory_complete=True)["state"], "candidate")

    def test_all_day_requires_explicit_valid_exclusive_dates(self):
        for change in ({"start": "20261212"}, {"start": "2026-W50-6"},
                       {"start": "2026-02-30"}, {"start": "2026-12-12T00:00:00Z"},
                       {"end": "2026-12-12"}, {"end": "2026-12-11"},
                       {"all_day": "true"}, {"all_day": False},
                       {"recurrence": "weekly"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                event_identity(self.all_day_event(**change))

    def test_all_day_unknown_inventory_never_grants_write(self):
        day = self.all_day_event()
        self.assertEqual(preview_event(day, [], inventory_complete=False)["state"], "inventory_unknown")
        row = {**day, "state": "failed", "verified": True}
        self.assertEqual(preview_event(day, [row], inventory_complete=True)["state"], "reconciliation_required")
        self.assertIs(preview_event(day, [], inventory_complete=True)["write_authorized"], False)

    def test_malformed_scoped_inventory_blocks(self):
        self.assertEqual(preview_event(self.event(), [self.receipt(start="bad")],
                                        inventory_complete=True)["state"], "inventory_unknown")

    def test_missing_scope_cannot_prove_absence(self):
        for key in ("account_scope", "calendar_id"):
            for value in (None, "", "   ", 7):
                row = self.receipt(**{key: value})
                result = preview_event(self.event(), [row], inventory_complete=True)
                self.assertEqual(result, {"state": "inventory_unknown", "write_authorized": False})

    def test_duplicate_takes_precedence_over_failed_attempt(self):
        for state in ("confirmed", "planned", "submitted", "unknown"):
            rows = [self.receipt(state="failed"), self.receipt(state=state)]
            for snapshot in (rows, rows[::-1]):
                result = preview_event(self.event(), snapshot, inventory_complete=True)
                self.assertEqual(result["state"], "duplicate_or_pending")
                self.assertIs(result["write_authorized"], False)

    def test_candidate_never_authorizes_write(self):
        result = preview_event(self.event(), [], inventory_complete=True)
        self.assertEqual(result["state"], "candidate")
        self.assertIs(result["write_authorized"], False)


if __name__ == "__main__":
    unittest.main()
