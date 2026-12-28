import json
import os
import tempfile
import unittest
import uuid

from haru_mailbox_bound_digest import bound_digest_v2
from haru_mailbox_expected_digest_ledger import (
    DigestConflict, ExpectedDigestLedger, LedgerCorrupt)
from haru_mailbox_gate import result_digest

T = "0123456789abcdef01234567"
JOB = "job-1"
EXEC = str(uuid.uuid4())


def digest(result="done", exec_id=EXEC):
    return bound_digest_v2(T, "review", JOB, exec_id, "ok", result)


def reply(result="done", **over):
    base = {"token": T, "kind": "review", "job_id": JOB,
            "execution_id": EXEC, "status": "ok", "error_code": None,
            "result": result, "digest_version": 2,
            "result_digest": digest(result)}
    base.update(over)
    return base


class Ledger(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.path = os.path.join(self.dir, "expected-digests.json")
        self.ledger = ExpectedDigestLedger(self.path)

    def tearDown(self):
        self.ledger.close()

    def test_record_bound_then_done_end_to_end(self):
        recorded = self.ledger.record_bound(T, "review", JOB, EXEC,
                                            digest())
        self.assertEqual(recorded, digest())
        self.assertTrue(self.ledger.check_done(T, "review", reply()))
        forged = reply("forged")
        self.assertFalse(self.ledger.check_done(T, "review", forged))

    def test_unrecorded_never_done(self):
        self.assertFalse(self.ledger.check_done(T, "review", reply()))
        self.ledger.record_bound(
            T, "probe", JOB, EXEC,
            bound_digest_v2(T, "probe", JOB, EXEC, "ok", "done"))
        self.assertFalse(self.ledger.check_done(T, "review", reply()))

    def test_first_record_wins_no_overwrite(self):
        self.ledger.record_bound(T, "review", JOB, EXEC, digest())
        self.assertEqual(
            self.ledger.record_bound(T, "review", JOB, EXEC, digest()),
            digest())
        with self.assertRaises(DigestConflict):
            self.ledger.record_bound(T, "review", JOB, EXEC,
                                     digest("other"))
        with self.assertRaises(DigestConflict):
            self.ledger.record_bound(T, "review", JOB,
                                     str(uuid.uuid4()), digest())
        self.assertTrue(self.ledger.check_done(T, "review", reply()))

    def test_legacy_entry_quarantined_never_done(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({f"{T}:review": {"token": T, "kind": "review",
                                        "digest": result_digest("done")}},
                      f)
        legacy = ExpectedDigestLedger(self.path)
        try:
            self.assertIsNone(legacy.expected_bound(T, "review"))
            self.assertFalse(legacy.check_done(T, "review", reply()))
            with self.assertRaises(DigestConflict):
                legacy.record_bound(T, "review", JOB, EXEC, digest())
        finally:
            legacy.close()

    def test_deprecated_unbound_recording_refuses(self):
        self.assertIsNone(self.ledger.record_result(T, "review", "done"))
        self.assertIsNone(self.ledger.record_digest(
            T, "review", result_digest("done")))
        self.assertFalse(os.path.exists(self.path))

    def test_invalid_inputs_rejected(self):
        for args in [("bad", "review", JOB, EXEC, digest()),
                     (T + "\n", "review", JOB, EXEC, digest()),
                     (T, "execute", JOB, EXEC, digest()),
                     (T, ["review"], JOB, EXEC, digest()),
                     (T, "review", "job-1\n", EXEC, digest()),
                     (T, "review", JOB, "not-uuid", digest()),
                     (T, "review", JOB, EXEC, "garbage"),
                     (T, "review", JOB, EXEC, "a" * 64 + "\n")]:
            with self.assertRaises(DigestConflict):
                self.ledger.record_bound(*args)
        self.assertFalse(os.path.exists(self.path))

    def test_persistence_roundtrip(self):
        self.ledger.record_bound(T, "review", JOB, EXEC,
                                 digest({"b": 2, "a": 1}))
        reopened = ExpectedDigestLedger(self.path)
        try:
            self.assertTrue(reopened.check_done(
                T, "review", reply({"a": 1, "b": 2})))
            self.assertFalse(reopened.check_done(
                T, "review", reply({"a": 1, "b": 3})))
        finally:
            reopened.close()

    def test_corrupt_store_fail_closed_not_reset(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(LedgerCorrupt):
            ExpectedDigestLedger(self.path)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({f"{T}:review": {"token": T, "kind": "review",
                                        "digest": "garbage"}}, f)
        with self.assertRaises(LedgerCorrupt):
            ExpectedDigestLedger(self.path)


if __name__ == "__main__":
    unittest.main()
