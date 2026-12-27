"""Offline synthetic properties for HARU document selection and delivery receipts."""
from pathlib import Path
import sys
import unittest

from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "personal-agent" / "server"))

from artifact_versions import check_reference, latest_approved
from delivery_receipts import delivery_status


RUN = settings(max_examples=120, derandomize=True, database=None)


def version(number, approved=True):
    digest = format(number, "064x")
    return {"artifact_id": "doc", "version": number, "sha256": digest,
            "verified_sha256": digest, "approved": approved}


class DocumentSelectionProperties(unittest.TestCase):
    @RUN
    @given(st.lists(st.integers(1, 999), min_size=2, max_size=12, unique=True), st.data())
    def test_latest_approved_is_order_independent(self, versions, data):
        newest = max(versions)
        rows = [version(n) for n in versions] + [version(newest + 1, False)]
        shuffled = data.draw(st.permutations(rows))
        result = latest_approved("doc", shuffled)
        self.assertEqual(result["version"], newest)
        self.assertEqual(result["sha256"], version(newest)["sha256"])
        older = min(versions)
        self.assertEqual(check_reference("doc", older, version(older)["sha256"], shuffled)["state"], "stale")
        self.assertEqual(check_reference("doc", newest, result["sha256"], shuffled)["state"], "approved")

    @RUN
    @given(st.integers(1, 200), st.booleans())
    def test_mismatched_new_revision_is_never_selected(self, n, reverse):
        bad = dict(version(n + 1), verified_sha256=version(n)["sha256"])
        rows = [version(n), bad]
        if reverse:
            rows.reverse()
        self.assertEqual(latest_approved("doc", rows),
                         {"state": "unknown", "reason": "invalid_approved_version"})


class DeliveryReceiptProperties(unittest.TestCase):
    @RUN
    @given(st.lists(st.sampled_from(("submitted", "delivered", "failed", "unknown")), max_size=12), st.data())
    def test_only_current_verified_receipts_affect_status(self, states, data):
        legitimate = [{"operation_id": "op", "attempt": 2, "verified": True,
                       "evidence_id": str(i), "state": state} for i, state in enumerate(states)]
        noise = [{"operation_id": op, "attempt": attempt, "verified": verified,
                  "evidence_id": "outside", "state": "delivered"}
                 for op, attempt, verified in [("elsewhere", 2, True), ("op", 1, True), ("op", 2, False)]]
        rows = data.draw(st.permutations(legitimate + noise))
        observed = set(states)
        if {"delivered", "failed"} <= observed or "unknown" in observed:
            expected = "unknown"
        else:
            expected = next((s for s in ("delivered", "failed", "submitted") if s in observed), "unknown")
        self.assertEqual(delivery_status("op", 2, rows)["state"], expected)


if __name__ == "__main__":
    unittest.main()
