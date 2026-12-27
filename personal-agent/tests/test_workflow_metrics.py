import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from workflow_metrics import summarize, summarize_with_rate


class WorkflowMetricsTests(unittest.TestCase):
    def test_counts_unique_evidence_and_only_completed_test_attempts(self):
        rows = [
            {"stage": "model", "evidence_id": "request-1"},
            {"stage": "test", "evidence_id": "suite-1", "status": "passed"},
            {"stage": "test", "evidence_id": "suite-1", "status": "failed"},
            {"stage": "test", "evidence_id": "suite-2", "status": "failed"},
            {"stage": "test", "evidence_id": "suite-3", "status": "skipped"},
            {"stage": "review", "evidence_id": "review-1"},
        ]
        self.assertEqual(summarize(rows), {
            "stages": {"model": 1, "test": 3, "review": 1},
            "test_passes": 0,
            "test_attempts": 1,
        })

    def test_missing_or_blank_stage_or_evidence_does_not_claim_an_id(self):
        rows = [
            {"stage": "", "evidence_id": "commit-1"},
            {"stage": "commit", "evidence_id": "  "},
            {"stage": "commit"},
            {"stage": "commit", "evidence_id": "commit-1"},
        ]
        self.assertEqual(summarize(rows), {
            "stages": {"commit": 1}, "test_passes": 0, "test_attempts": 0,
        })

    def test_malformed_records_do_not_interrupt_or_inflate_metrics(self):
        # UX-17-3: synthetic evidence in a single-pass stream.
        rows = iter([None, [], "invalid", 1,
                     {"stage": "test", "evidence_id": "a", "status": "failed"},
                     {"stage": "test", "evidence_id": "b", "status": "passed"}])
        self.assertEqual(summarize_with_rate(rows), {
            "stages": {"test": 2}, "test_attempts": 2,
            "test_passes": 1, "test_success_rate": 0.5,
        })

    def test_conflicting_receipts_are_not_order_dependent(self):
        rows = [
            {"stage": "test", "evidence_id": "x", "status": "passed"},
            {"stage": "test", "evidence_id": "x", "status": "failed"},
            {"stage": "test", "evidence_id": "y", "status": "passed"},
            {"stage": "review", "evidence_id": "y"},
            {"stage": "test", "evidence_id": "z", "status": "passed"},
            {"stage": "test", "evidence_id": "z", "status": "passed"},
        ]
        expected = {"stages": {"test": 2}, "test_attempts": 1,
                    "test_passes": 1, "test_success_rate": 1.0}
        self.assertEqual(summarize_with_rate(iter(rows)), expected)
        self.assertEqual(summarize_with_rate(reversed(rows)), expected)

    def test_empty_input_has_a_zero_denominator(self):
        self.assertEqual(summarize([]), {"stages": {}, "test_passes": 0, "test_attempts": 0})

    def test_test_success_rate_uses_the_existing_denominator(self):
        rows = [
            {"stage": "test", "evidence_id": "a", "status": "passed"},
            {"stage": "test", "evidence_id": "b", "status": "failed"},
            {"stage": "test", "evidence_id": "a", "status": "failed"},
            {"stage": "test", "evidence_id": "c", "status": "skipped"},
        ]
        self.assertEqual(summarize_with_rate(rows), {
            **summarize(rows), "test_success_rate": 0.0,
        })

    def test_test_success_rate_distinguishes_zero_attempts_from_zero_passes(self):
        self.assertIsNone(summarize_with_rate([])["test_success_rate"])
        rows = [{"stage": "test", "evidence_id": "a", "status": "failed"}]
        self.assertEqual(summarize_with_rate(rows)["test_success_rate"], 0.0)


if __name__ == "__main__":
    unittest.main()
