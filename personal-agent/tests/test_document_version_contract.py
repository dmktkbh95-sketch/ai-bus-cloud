"""Select only explicitly approved artifact revisions before stale-version checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from document_version_contract import latest_approved_version


class DocumentVersionContract(unittest.TestCase):
    def test_only_latest_explicitly_approved_revision_is_selected(self):
        versions = [
            {"version": 9, "approved": False},
            {"version": 1, "approved": True},
            {"version": 7, "approved": True},
            {"version": 2, "approved": True},
        ]
        self.assertEqual(latest_approved_version(versions), 7)
        self.assertEqual(latest_approved_version(list(reversed(versions))), 7)

    def test_missing_or_invalid_approval_cannot_select_a_revision(self):
        malformed = [{"version": True, "approved": True},
                     {"version": "9", "approved": True},
                     {"version": 8, "approved": 1},
                     {"version": 3}, {"version": -1, "approved": True}, None]
        self.assertIsNone(latest_approved_version(malformed))
        self.assertIsNone(latest_approved_version([]))

    def test_custom_types_cannot_impose_approval_or_comparison(self):
        class ForgedInt(int):
            def __gt__(self, other):
                raise AssertionError("untrusted version comparison")
        class ForgedApproval:
            def __bool__(self):
                raise AssertionError("untrusted boolean")
            def __eq__(self, other):
                raise AssertionError("untrusted approval equality")
        class ForgedDict(dict):
            def get(self, *args):
                raise AssertionError("untrusted dictionary lookup")
        class ForgedKey(str):
            def __eq__(self, other):
                raise AssertionError("untrusted key equality")
            __hash__ = str.__hash__
        forged = [ForgedDict(approved=True, version=99),
                  {ForgedKey("approved"): True, "version": 99},
                  {"approved": True, "version": ForgedInt(99)},
                  {"approved": ForgedApproval(), "version": 100}]
        self.assertIsNone(latest_approved_version(forged))
        self.assertEqual(latest_approved_version(
            forged + [{"approved": True, "version": 4}]), 4)

    def test_malformed_container_and_positive_exact_integers(self):
        class ForgedList(list):
            def __iter__(self):
                raise AssertionError("untrusted iterator")
        for records in (None, 1, "approved", {"approved": True, "version": 99},
                        ForgedList([{"approved": True, "version": 99}])):
            with self.subTest(records_type=type(records).__name__):
                self.assertIsNone(latest_approved_version(records))
        zero = {"approved": True, "version": 0}
        floating = {"approved": True, "version": 99.0}
        huge = {"approved": True, "version": 10**100}
        self.assertIsNone(latest_approved_version([zero, floating]))
        self.assertEqual(latest_approved_version((zero, floating, huge)), 10**100)
