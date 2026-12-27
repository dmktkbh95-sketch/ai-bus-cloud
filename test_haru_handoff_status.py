"""UX-13-3 synthetic task receipts only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from handoff_receipt_contract import handoff_receipt, handoff_status


class HandoffStatusTests(unittest.TestCase):
    def setUp(self):
        self.yes = handoff_receipt("task", 2, True)
        self.no = handoff_receipt("task", 2, False)

    def status(self, *rows):
        return handoff_status("task", 2, iter(rows))

    def test_exact_revision_only(self):
        self.assertEqual(self.status(), "pending")
        self.assertEqual(self.status(dict(self.yes, version=1),
                                     dict(self.yes, task_id="other")), "pending")
        self.assertEqual(self.status(self.no), "declined")
        self.assertEqual(self.status(self.yes, dict(self.yes)), "acknowledged")

    def test_conflicts_and_newer_evidence_block_reuse(self):
        for row in (self.no, dict(self.yes, version=3)):
            for rows in ((row, self.yes), (self.yes, row)):
                self.assertEqual(self.status(*rows), "unknown")

    def test_bad_evidence_blocks_acceptance(self):
        for row in (None, {}, dict(self.yes, version=True),
                    dict(self.yes, accepted=1), dict(self.yes, accepted="false")):
            self.assertEqual(self.status(self.yes, row), "unknown")

    def test_invalid_request(self):
        with self.assertRaises(ValueError):
            handoff_status("task", True, [])


if __name__ == "__main__":
    unittest.main()
