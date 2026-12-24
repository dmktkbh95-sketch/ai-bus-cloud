"""Synthetic contract regressions; no external calls."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from delivery_receipts import delivery_status
from artifact_versions import latest_approved, check_reference


class DeliveryReceiptTests(unittest.TestCase):
    def receipt(self, state, ident="e1", **changes):
        return dict({"operation_id": "op1", "attempt": 1, "verified": True,
                     "state": state, "evidence_id": ident}, **changes)

    def test_silence_is_unknown(self):
        self.assertEqual(delivery_status("op1", 1, [])["state"], "unknown")

    def test_submission_not_delivery(self):
        self.assertEqual(delivery_status("op1", 1, [self.receipt("submitted")])["state"],
                         "submitted")

    def test_explicit_delivery(self):
        rows = [self.receipt("submitted"), self.receipt("delivered", "e2")]
        self.assertEqual(delivery_status("op1", 1, rows)["state"], "delivered")
        self.assertEqual(delivery_status("op1", 1, list(reversed(rows)))["state"],
                         "delivered")

    def test_unverified_or_other_attempt(self):
        rows = [self.receipt("delivered", verified=False),
                self.receipt("delivered", attempt=2),
                self.receipt("delivered", operation_id="op2")]
        self.assertEqual(delivery_status("op1", 1, rows)["state"], "unknown")

    def test_conflicting_terminal_receipts(self):
        rows = [self.receipt("failed"), self.receipt("delivered", "e2")]
        self.assertEqual(delivery_status("op1", 1, rows)["state"], "unknown")

    def test_duplicate_evidence_conflict(self):
        rows = [self.receipt("submitted"), self.receipt("delivered")]
        self.assertEqual(delivery_status("op1", 1, rows)["reason"],
                         "conflicting_evidence_id")

    def test_verified_timeout_is_uncertain_even_after_submission(self):
        timeout = self.receipt("timeout", "e2")
        for state in ("submitted", "delivered", "failed"):
            rows = [self.receipt(state), timeout, timeout.copy()]
            for snapshot in (rows, rows[::-1]):
                self.assertEqual(delivery_status("op1", 1, snapshot),
                                 {"state": "unknown", "reason": "uncertain_receipt"})
        self.assertEqual(timeout["state"], "timeout")

    def test_timeout_respects_evidence_scope_and_identity(self):
        rows = [self.receipt("delivered"), self.receipt("timeout", attempt=2),
                self.receipt("timeout", verified=False), self.receipt("timeout", operation_id="op2")]
        self.assertEqual(delivery_status("op1", 1, rows)["state"], "delivered")
        self.assertEqual(delivery_status("op1", 1, [*rows, self.receipt("timeout")])["reason"],
                         "conflicting_evidence_id")

    def test_failure_and_uncertainty(self):
        self.assertEqual(delivery_status("op1", 1, [self.receipt("failed")])["state"],
                         "failed")
        rows = [self.receipt("delivered"), self.receipt("unknown", "e2")]
        self.assertEqual(delivery_status("op1", 1, rows)["state"], "unknown")


class ArtifactVersionTests(unittest.TestCase):
    def version(self, number, digest="a"*64, **changes):
        return dict({"artifact_id": "doc", "version": number, "sha256": digest,
                     "verified_sha256": digest, "approved": True}, **changes)

    def test_latest_approved_not_latest_draft(self):
        rows = [self.version(1), self.version(2, "b"*64),
                self.version(3, "c"*64, approved=False)]
        self.assertEqual(latest_approved("doc", rows)["version"], 2)
        self.assertEqual(latest_approved("doc", list(reversed(rows)))["version"], 2)

    def test_stale_reference(self):
        rows = [self.version(1), self.version(2, "b"*64)]
        self.assertEqual(check_reference("doc", 1, "a"*64, rows)["state"], "stale")
        self.assertEqual(check_reference("doc", 2, "a"*64, rows)["state"], "unknown")
        self.assertEqual(check_reference("doc", 2, "b"*64, rows)["state"], "approved")

    def test_unverified_approved_metadata(self):
        rows = [self.version(1), self.version(2, verified_sha256="b"*64)]
        self.assertEqual(latest_approved("doc", rows)["state"], "unknown")

    def test_conflicting_same_version(self):
        rows = [self.version(1), self.version(1, "b"*64)]
        self.assertEqual(latest_approved("doc", rows)["reason"],
                         "conflicting_approved_version")

    def test_conflicting_latest_approval_never_resolves(self):
        approved = self.version(2)
        for digest in ("a"*64, "b"*64):
            draft = self.version(2, digest, approved=False)
            for pair in ([draft, approved], [approved, draft]):
                with self.subTest(pair=pair):
                    rows = [self.version(1), *pair]
                    self.assertEqual(latest_approved("doc", iter(rows)), {
                        "state": "unknown", "reason": "conflicting_approval_state"})
                    self.assertEqual(check_reference("doc", 2, "a"*64, rows)["state"],
                                     "unknown")

    def test_malformed_unconfirmed_version_is_unknown(self):
        approved = self.version(2)
        for invalid in (None, "2", True, 0, -1):
            draft = self.version(invalid, approved=False)
            for rows in ([approved, draft], [draft, approved]):
                with self.subTest(invalid=invalid):
                    self.assertEqual(latest_approved("doc", rows)["state"], "unknown")
                    self.assertEqual(check_reference("doc", 2, "a"*64, rows)["state"], "unknown")
        unrelated = self.version("2", approved=False, artifact_id="other")
        self.assertEqual(latest_approved("doc", [approved, unrelated])["version"], 2)

    def test_old_or_unrelated_drafts_do_not_block_latest(self):
        rows = [self.version(1), self.version(1, approved=False),
                self.version(2, approved=False, artifact_id="other"),
                self.version(2), self.version(2), self.version(3, approved=False)]
        self.assertEqual(latest_approved("doc", iter(rows))["version"], 2)

    def test_other_artifact_and_empty(self):
        self.assertEqual(latest_approved("doc", [])["state"], "unknown")
        self.assertEqual(latest_approved("doc", [self.version(2, artifact_id="other")])
                         ["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
