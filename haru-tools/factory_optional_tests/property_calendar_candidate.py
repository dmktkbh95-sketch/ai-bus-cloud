"""Optional Hypothesis checks for HARU UX-11-3; synthetic data only.

Run from repository root:
  python -m unittest discover -s haru-tools/factory_optional_tests -p property_calendar_candidate.py
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "personal-agent" / "server"))
from calendar_candidate import event_identity, preview_event


@st.composite
def timed_events(draw):
    minute = draw(st.integers(0, 365 * 24 * 60))
    length = draw(st.integers(1, 8 * 60))
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=minute)
    end = start + timedelta(minutes=length)
    return {
        "account_scope": "synthetic-account",
        "calendar_id": "synthetic-calendar",
        "title": "주간 Meeting",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "user_confirmed": True,
    }


class GeneratedCalendarProperties(unittest.TestCase):
    @settings(max_examples=120, derandomize=True, database=None, deadline=None)
    @given(event=timed_events(), offset=st.integers(-48, 56))
    def test_same_event_in_another_timezone_blocks_duplicate(self, event, offset):
        zone = timezone(timedelta(minutes=15 * offset))
        row = {
            **event,
            "start": datetime.fromisoformat(event["start"]).astimezone(zone).isoformat(),
            "end": datetime.fromisoformat(event["end"]).astimezone(zone).isoformat(),
            "title": "  주간\tＭＥＥＴＩＮＧ  ",
            "state": "confirmed",
            "verified": True,
        }
        self.assertEqual(event_identity(event), event_identity(row))
        self.assertEqual(
            preview_event(event, [row], inventory_complete=True),
            {"state": "duplicate_or_pending", "identity": event_identity(event),
             "write_authorized": False},
        )

    @settings(max_examples=120, derandomize=True, database=None, deadline=None)
    @given(event=timed_events(), extra=st.integers(1, 4 * 60))
    def test_distinct_duration_stays_separate(self, event, extra):
        later_end = datetime.fromisoformat(event["end"]) + timedelta(minutes=extra)
        row = {**event, "end": later_end.isoformat(), "state": "confirmed", "verified": True}
        self.assertNotEqual(event_identity(event), event_identity(row))
        self.assertEqual(
            preview_event(event, [row], inventory_complete=True),
            {"state": "candidate", "identity": event_identity(event), "write_authorized": False},
        )
