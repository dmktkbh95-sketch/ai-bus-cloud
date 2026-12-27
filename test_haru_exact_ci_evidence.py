import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from exact_ci_evidence import assess_ci, REQUIRED_WORKFLOWS, REPOSITORY_ID

HEAD = "a" * 40


class ExactCIEvidenceTests(unittest.TestCase):
    def row(self, workflow, **changes):
        return dict({"workflow_id": workflow, "id": workflow + 1,
                     "repository_id": REPOSITORY_ID, "head_sha": HEAD,
                     "event": "pull_request", "run_number": 10, "run_attempt": 1,
                     "status": "completed", "conclusion": "success"}, **changes)

    def rows(self):
        return [self.row(w) for w in REQUIRED_WORKFLOWS]

    def assess(self, rows, **kwargs):
        return assess_ci(HEAD, kwargs.pop("observed_head", HEAD), rows,
                         **dict({"snapshot_complete": True, "source_verified": True}, **kwargs))

    def test_pass_is_not_publication_or_review(self):
        result = self.assess(self.rows())
        self.assertEqual(result["state"], "passed")
        self.assertIs(result["publication_authorized"], False)
        self.assertIs(result["independent_review_confirmed"], False)

    def test_incomplete_or_untrusted_snapshot(self):
        for kw in ({"snapshot_complete": False}, {"source_verified": False},
                   {"source_verified": "true"}):
            self.assertEqual(self.assess(self.rows(), **kw)["state"], "unverified_snapshot")

    def test_head_drift(self):
        self.assertEqual(self.assess(self.rows(), observed_head="b"*40)["state"], "head_changed")

    def test_stale_success_does_not_cover_current_head(self):
        rows = [self.rows()[0], self.row(REQUIRED_WORKFLOWS[1], head_sha="b"*40)]
        self.assertEqual(self.assess(rows)["checks"][str(REQUIRED_WORKFLOWS[1])], "missing")

    def test_latest_attempt_failure_blocks_prior_success(self):
        rows = self.rows() + [self.row(REQUIRED_WORKFLOWS[0], run_attempt=2, conclusion="failure")]
        self.assertEqual(self.assess(rows)["state"], "blocked")
        self.assertEqual(self.assess(list(reversed(rows)))["state"], "blocked")

    def test_latest_run_pending_blocks(self):
        rows = self.rows() + [self.row(REQUIRED_WORKFLOWS[0], run_number=11, status="in_progress", conclusion=None)]
        self.assertEqual(self.assess(rows)["checks"][str(REQUIRED_WORKFLOWS[0])], "pending")

    def test_non_success_conclusions_never_pass(self):
        for conclusion in ("skipped", "cancelled", "neutral", "timed_out", None):
            self.assertEqual(self.assess([self.rows()[0],
                self.row(REQUIRED_WORKFLOWS[1], conclusion=conclusion)])["state"], "blocked")

    def test_wrong_repository_or_event_rejected(self):
        for kw in ({"repository_id": 123}, {"event": "push"}, {"run_attempt": True}):
            self.assertEqual(self.assess([self.row(REQUIRED_WORKFLOWS[0], **kw)])["state"], "invalid_snapshot")

    def test_conflicting_latest_receipt(self):
        self.assertEqual(self.assess(self.rows()+[
            self.row(REQUIRED_WORKFLOWS[0], conclusion="failure")])["state"], "conflicting_evidence")

    def test_one_run_id_cannot_prove_two_required_workflows(self):
        rows = [self.rows()[0], self.row(REQUIRED_WORKFLOWS[1], id=self.rows()[0]["id"])]
        for snapshot in (rows, rows[::-1]):
            with self.subTest(snapshot=snapshot):
                result = self.assess(snapshot)
                self.assertEqual(result["state"], "invalid_snapshot")
                self.assertIs(result["publication_authorized"], False)

    def test_required_workflow_and_repository_ids_must_be_exact_integers(self):
        first, second = self.rows()
        for malformed in (dict(first, workflow_id=float(first["workflow_id"])),
                          dict(first, repository_id=float(REPOSITORY_ID))):
            with self.subTest(malformed=malformed):
                self.assertEqual(self.assess([malformed, second])["state"], "invalid_snapshot")

    def test_identical_receipt_and_same_workflow_rerun_are_allowed(self):
        first, second = self.rows()
        rows = [first, second, dict(first), dict(first, run_attempt=2)]
        for snapshot in (rows, rows[::-1]):
            self.assertEqual(self.assess(snapshot)["state"], "passed")

    def test_unknown_workflow_cannot_replace_required(self):
        self.assertEqual(self.assess([self.rows()[0], self.row(999)])["state"], "blocked")


if __name__ == "__main__":
    unittest.main()
