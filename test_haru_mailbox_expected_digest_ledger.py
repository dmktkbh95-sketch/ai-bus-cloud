import json
import os
import tempfile
import unittest

from haru_mailbox_expected_digest_ledger import (DigestConflict, ExpectedDigestLedger,
                                    LedgerCorrupt)
from haru_mailbox_gate import result_digest

T = "0123456789abcdef01234567"


def reply(result="done", **over):
    base = {"token": T, "kind": "review", "status": "ok",
            "error_code": None, "result": result}
    base.update(over)
    return base


class Ledger(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "expected-digests.json")
        self.ledger = ExpectedDigestLedger(self.path)

    def test_record_then_done_end_to_end(self):
        digest = self.ledger.record_result(T, "review", "done")
        self.assertEqual(digest, result_digest("done"))
        self.assertTrue(self.ledger.check_done(T, "review", reply()))
        # Substituted result fails even with self-recomputed digest.
        forged = reply("forged", result_digest=result_digest("forged"))
        self.assertFalse(self.ledger.check_done(T, "review", forged))

    def test_unrecorded_never_done(self):
        self.assertFalse(self.ledger.check_done(T, "review", reply()))
        self.ledger.record_result(T, "probe", "done")  # other kind
        self.assertFalse(self.ledger.check_done(T, "review", reply()))

    def test_first_record_wins_no_overwrite(self):
        self.ledger.record_result(T, "review", "done")
        self.assertEqual(self.ledger.record_result(T, "review", "done"),
                         result_digest("done"))  # idempotent
        with self.assertRaises(DigestConflict):
            self.ledger.record_result(T, "review", "other")
        self.assertTrue(self.ledger.check_done(T, "review", reply()))

    def test_invalid_inputs_rejected(self):
        for args in [("bad", "review", "done"), (T, "execute", "done"),
                     (T, "review", ""), (T, "review", {"v": float("nan")})]:
            self.assertIsNone(self.ledger.record_result(*args))
        self.assertIsNone(self.ledger.record_digest(T, "review", "garbage"))
        self.assertFalse(os.path.exists(self.path))

    def test_persistence_roundtrip(self):
        self.ledger.record_result(T, "review", {"b": 2, "a": 1})
        reopened = ExpectedDigestLedger(self.path)
        self.assertTrue(reopened.check_done(
            T, "review", reply({"a": 1, "b": 2})))
        self.assertFalse(reopened.check_done(
            T, "review", reply({"a": 1, "b": 3})))

    def test_corrupt_store_fail_closed_not_reset(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(LedgerCorrupt):
            ExpectedDigestLedger(self.path)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json")  # untouched
        # Structurally valid JSON but invalid entry also quarantines.
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({f"{T}:review": {"token": T, "kind": "review",
                                        "digest": "garbage"}}, f)
        with self.assertRaises(LedgerCorrupt):
            ExpectedDigestLedger(self.path)


if __name__ == "__main__":
    unittest.main()
