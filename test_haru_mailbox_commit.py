import json
import os
import tempfile
import unittest

from haru_mailbox_expected_digest_ledger import ExpectedDigestLedger
from haru_mailbox_commit import commit_reply, verify_committed
from haru_mailbox_gate import result_digest

T = "0123456789abcdef01234567"


class RecordingLedger:
    """Wraps the real ledger; asserts commit order from inside."""

    def __init__(self, inner, replies_dir):
        self.inner = inner
        self.replies_dir = replies_dir
        self.calls = []

    def record_result(self, token, kind, result):
        path = os.path.join(self.replies_dir, f"{token}.json")
        # Step 1 must already be durable/visible before recording.
        assert os.path.exists(path), "record before reply save"
        with open(path, encoding="utf-8") as f:
            assert json.load(f)["result"] == result
        self.calls.append("record")
        return self.inner.record_result(token, kind, result)

    def check_done(self, token, kind, reply):
        assert self.calls == ["record"], "DONE check before record"
        self.calls.append("check")
        return self.inner.check_done(token, kind, reply)


class FailingLedger:
    def __init__(self, mode):
        self.mode = mode

    def record_result(self, token, kind, result):
        if self.mode == "raise":
            raise OSError("disk full (injected)")
        return None  # mode == "none"

    def check_done(self, token, kind, reply):
        raise AssertionError("DONE check must not run after record failure")


class Commit(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.replies = os.path.join(self.dir, "replies")
        self.ledger_path = os.path.join(self.dir, "expected-digests.json")
        self.ledger = ExpectedDigestLedger(self.ledger_path)
        self.path = os.path.join(self.replies, f"{T}.json")

    def read_bytes(self):
        with open(self.path, "rb") as f:
            return f.read()

    def read_reply(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_happy_path_order_and_done(self):
        ledger = RecordingLedger(self.ledger, self.replies)
        out = commit_reply(self.replies, ledger, T, "review", "done")
        self.assertTrue(out.done)
        self.assertEqual((out.phase, out.reason), ("DONE", "committed"))
        self.assertEqual(out.digest, result_digest("done"))
        self.assertEqual(ledger.calls, ["record", "check"])
        saved = self.read_reply()
        self.assertEqual(saved["result_digest"], result_digest("done"))
        self.assertTrue(verify_committed(self.replies, self.ledger,
                                         T, "review"))
        # No stray tmp files left behind.
        self.assertEqual(os.listdir(self.replies), [f"{T}.json"])

    def test_record_failure_fail_closed_then_identical_retry_recovers(self):
        for mode in ("raise", "none"):
            with self.subTest(mode=mode):
                self.setUp()
                out = commit_reply(self.replies, FailingLedger(mode),
                                   T, "review", "done")
                self.assertFalse(out.done)
                self.assertEqual(out.reason, "record_failed")
                # Reply file exists but DONE is impossible: no digest
                # was recorded on the trusted side.
                self.assertTrue(os.path.exists(self.path))
                self.assertFalse(verify_committed(
                    self.replies, self.ledger, T, "review"))
                # Identical retry (crash recovery) records and passes,
                # without rewriting the reply file.
                before = self.read_bytes()
                out2 = commit_reply(self.replies, self.ledger,
                                    T, "review", "done")
                self.assertTrue(out2.done)
                self.assertTrue(out2.idempotent)
                self.assertEqual(self.read_bytes(), before)

    def test_digest_conflict_fail_closed(self):
        # Trusted side already recorded a different result for T.
        self.ledger.record_result(T, "review", "other")
        out = commit_reply(self.replies, self.ledger, T, "review", "done")
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "digest_conflict")
        self.assertFalse(verify_committed(self.replies, self.ledger,
                                          T, "review"))
        # Ledger still holds the first digest.
        self.assertEqual(self.ledger.expected_digest(T, "review"),
                         result_digest("other"))

    def test_idempotent_recommit(self):
        first = commit_reply(self.replies, self.ledger, T, "review",
                             {"b": 2, "a": 1})
        before = self.read_bytes()
        second = commit_reply(self.replies, self.ledger, T, "review",
                              {"a": 1, "b": 2})  # key order irrelevant
        self.assertTrue(first.done and second.done)
        self.assertTrue(second.idempotent)
        self.assertEqual(self.read_bytes(), before)

    def test_conflict_different_result_rejected_no_overwrite(self):
        self.assertTrue(commit_reply(self.replies, self.ledger,
                                     T, "review", "done").done)
        before = self.read_bytes()
        out = commit_reply(self.replies, self.ledger, T, "review", "forged")
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "conflict_existing_reply")
        self.assertEqual(self.read_bytes(), before)
        # Original still DONE; forged result never recorded.
        self.assertTrue(verify_committed(self.replies, self.ledger,
                                         T, "review"))
        self.assertEqual(self.ledger.expected_digest(T, "review"),
                         result_digest("done"))
        # Different kind for same token is also a conflict.
        out2 = commit_reply(self.replies, self.ledger, T, "probe", "done")
        self.assertEqual(out2.reason, "conflict_existing_reply")

    def test_corrupt_or_symlink_existing_reply_fail_closed(self):
        os.makedirs(self.replies)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        out = commit_reply(self.replies, self.ledger, T, "review", "done")
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "existing_reply_corrupt")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json")  # untouched
        self.assertIsNone(self.ledger.expected_digest(T, "review"))
        # Symlink in place of the reply file is never followed/trusted.
        os.unlink(self.path)
        target = os.path.join(self.dir, "target.json")
        with open(target, "w", encoding="utf-8") as f:
            json.dump({"token": T, "kind": "review", "status": "ok",
                       "error_code": None, "result": "done"}, f)
        os.symlink(target, self.path)
        out2 = commit_reply(self.replies, self.ledger, T, "review", "done")
        self.assertFalse(out2.done)
        self.assertEqual(out2.reason, "existing_reply_symlink")
        self.assertFalse(verify_committed(self.replies, self.ledger,
                                          T, "review"))

    def test_invalid_inputs_write_nothing(self):
        cases = [("../escape", "review", "done"), ("BAD", "review", "done"),
                 (T, "execute", "done"), (T, "review", ""),
                 (T, "review", "  "), (T, "review", {"v": float("nan")}),
                 (T, "review", None)]
        for token, kind, result in cases:
            out = commit_reply(self.replies, self.ledger, token, kind, result)
            self.assertFalse(out.done, (token, kind, result))
            self.assertEqual(out.reason, "invalid_input")
        self.assertFalse(os.path.exists(self.replies))
        self.assertFalse(os.path.exists(self.ledger_path))

    def test_error_reply_saved_never_done_blocks_later_ok(self):
        out = commit_reply(self.replies, self.ledger, T, "review", None,
                           status="blocked", error_code="runtime_error")
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "error_reply_saved")
        self.assertEqual(self.read_reply()["error_code"], "runtime_error")
        self.assertIsNone(self.ledger.expected_digest(T, "review"))
        self.assertFalse(verify_committed(self.replies, self.ledger,
                                          T, "review"))
        # First write wins: a later ok for the same token conflicts.
        out2 = commit_reply(self.replies, self.ledger, T, "review", "done")
        self.assertEqual(out2.reason, "conflict_existing_reply")

    def test_legacy_reply_without_digest_recovers(self):
        # Reply saved by the old path (no result_digest, no record):
        # identical commit records the digest and reaches DONE.
        os.makedirs(self.replies)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"token": T, "kind": "review", "status": "ok",
                       "error_code": None, "result": "done"}, f)
        out = commit_reply(self.replies, self.ledger, T, "review", "done")
        self.assertTrue(out.done)
        self.assertTrue(out.idempotent)

    def test_tampered_reply_after_commit_not_done(self):
        self.assertTrue(commit_reply(self.replies, self.ledger,
                                     T, "review", "done").done)
        saved = self.read_reply()
        saved["result"] = "forged"
        saved["result_digest"] = result_digest("forged")  # self-attesting
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(saved, f)
        self.assertFalse(verify_committed(self.replies, self.ledger,
                                          T, "review"))


if __name__ == "__main__":
    unittest.main()
