import json
import os
import tempfile
import unittest
import uuid

from haru_mailbox_bound_digest import bound_digest_v2
from haru_mailbox_commit import commit_reply, verify_committed
from haru_mailbox_done_registry import DoneRegistry
from haru_mailbox_expected_digest_ledger import ExpectedDigestLedger

T = "0123456789abcdef01234567"
JOB = "job-1"


class RecordingLedger:
    """Wraps the real ledger; asserts record-before-publish order."""

    def __init__(self, inner, replies_dir):
        self.inner = inner
        self.replies_dir = replies_dir
        self.calls = []

    def record_bound(self, token, kind, job_id, execution_id, digest):
        path = os.path.join(self.replies_dir, f"{token}.json")
        assert not os.path.exists(path), "publish before record"
        self.calls.append("record")
        return self.inner.record_bound(token, kind, job_id,
                                       execution_id, digest)

    def expected_bound(self, token, kind):
        return self.inner.expected_bound(token, kind)


class FailingLedger:
    def record_bound(self, *args):
        raise OSError("disk full (injected)")

    def expected_bound(self, token, kind):
        return None


class Commit(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.replies = os.path.join(self.dir, "replies")
        self.ledger_path = os.path.join(self.dir, "expected-digests.json")
        self.ledger = ExpectedDigestLedger(self.ledger_path)
        self.registry = DoneRegistry(os.path.join(self.dir, "done.json"))
        self.exec_id = str(uuid.uuid4())
        self.path = os.path.join(self.replies, f"{T}.json")

    def tearDown(self):
        self.ledger.close()
        self.registry.close()

    def commit(self, result="done", token=T, kind="review", **kw):
        ledger = kw.pop("ledger", self.ledger)
        args = dict(job_id=JOB, execution_id=self.exec_id)
        args.update(kw)
        return commit_reply(self.replies, ledger, self.registry,
                            token, kind, result, **args)

    def digest(self, result="done", kind="review"):
        return bound_digest_v2(T, kind, JOB, self.exec_id, "ok", result)

    def read_bytes(self):
        with open(self.path, "rb") as f:
            return f.read()

    def read_reply(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_happy_path_order_and_done(self):
        ledger = RecordingLedger(self.ledger, self.replies)
        out = self.commit(ledger=ledger)
        self.assertTrue(out.done)
        self.assertEqual((out.phase, out.reason), ("DONE", "committed"))
        self.assertEqual(out.digest, self.digest())
        self.assertEqual(ledger.calls, ["record"])
        saved = self.read_reply()
        self.assertEqual(saved["result_digest"], self.digest())
        self.assertEqual(saved["digest_version"], 2)
        self.assertTrue(verify_committed(self.replies, self.ledger, self.registry,
                                         T, "review", JOB,
                                         self.exec_id))
        self.assertEqual(os.listdir(self.replies), [f"{T}.json"])

    def test_record_failure_fail_closed_then_retry_recovers(self):
        out = self.commit(ledger=FailingLedger())
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "record_failed")
        # Record-before-publish: no reply file was published.
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(verify_committed(
            self.replies, self.ledger, self.registry, T, "review", JOB, self.exec_id))
        out2 = self.commit()
        self.assertTrue(out2.done)
        self.assertFalse(out2.idempotent)

    def test_bound_conflict_fail_closed(self):
        # Trusted side already recorded a different result for T.
        self.ledger.record_bound(T, "review", JOB, self.exec_id,
                                 self.digest("other"))
        out = self.commit()
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "bound_conflict")
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.ledger.expected_digest(T, "review"),
                         self.digest("other"))

    def test_idempotent_recommit(self):
        first = self.commit({"b": 2, "a": 1})
        before = self.read_bytes()
        second = self.commit({"a": 1, "b": 2})
        self.assertTrue(first.done and second.done)
        self.assertTrue(second.idempotent)
        self.assertEqual(self.read_bytes(), before)

    def test_conflict_different_result_rejected_no_overwrite(self):
        self.assertTrue(self.commit().done)
        before = self.read_bytes()
        out = self.commit("forged")
        self.assertFalse(out.done)
        self.assertIn(out.reason,
                      ("bound_conflict", "registry_conflict",
                       "conflict_existing_reply"))
        self.assertEqual(self.read_bytes(), before)
        self.assertTrue(verify_committed(self.replies, self.ledger, self.registry,
                                         T, "review", JOB,
                                         self.exec_id))
        out2 = self.commit(kind="probe")
        self.assertFalse(out2.done)

    def test_corrupt_or_symlink_existing_reply_fail_closed(self):
        os.makedirs(self.replies)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        out = self.commit()
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "existing_reply_corrupt")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json")
        os.unlink(self.path)
        target = os.path.join(self.dir, "target.json")
        with open(target, "w", encoding="utf-8") as f:
            json.dump({"token": T, "kind": "review", "status": "ok",
                       "error_code": None, "result": "done"}, f)
        os.symlink(target, self.path)
        out2 = self.commit()
        self.assertFalse(out2.done)
        self.assertEqual(out2.reason, "existing_reply_symlink")
        self.assertFalse(verify_committed(self.replies, self.ledger, self.registry,
                                          T, "review", JOB,
                                          self.exec_id))

    def test_invalid_inputs_write_nothing(self):
        cases = [("../escape", "review", "done", {}),
                 ("BAD", "review", "done", {}),
                 (T + "\n", "review", "done", {}),
                 (T, "execute", "done", {}),
                 (T, ["review"], "done", {}),
                 (T, "review", "", {}),
                 (T, "review", {"v": float("nan")}, {}),
                 (T, "review", {"v": "\ud800"}, {}),
                 (T, "review", None, {}),
                 (T, "review", "done", {"job_id": None}),
                 (T, "review", "done", {"execution_id": None}),
                 (T, "review", "done", {"job_id": "job-1\n"})]
        for token, kind, result, kw in cases:
            out = self.commit(result, token=token, kind=kind, **kw)
            self.assertFalse(out.done, (token, kind, result))
            self.assertEqual(out.reason, "invalid_input")
        self.assertFalse(os.path.exists(self.replies))
        self.assertFalse(os.path.exists(self.ledger_path))

    def test_error_reply_saved_never_done_blocks_later_ok(self):
        out = self.commit(None, status="blocked",
                          error_code="runtime_error")
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "error_reply_saved")
        self.assertEqual(self.read_reply()["error_code"], "runtime_error")
        self.assertIsNone(self.ledger.expected_digest(T, "review"))
        self.assertFalse(verify_committed(self.replies, self.ledger, self.registry,
                                          T, "review", JOB,
                                          self.exec_id))
        out2 = self.commit()
        self.assertEqual(out2.reason, "conflict_existing_reply")

    def test_legacy_reply_without_binding_never_done(self):
        # Legacy unbound reply: conflict, never overwritten, new
        # token required.
        os.makedirs(self.replies)
        legacy = {"token": T, "kind": "review", "status": "ok",
                  "error_code": None, "result": "done"}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(legacy, f)
        out = self.commit()
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "conflict_existing_reply")
        self.assertEqual(self.read_reply(), legacy)

    def test_tampered_reply_after_commit_not_done(self):
        self.assertTrue(self.commit().done)
        saved = self.read_reply()
        saved["result"] = "forged"
        saved["result_digest"] = self.digest("forged")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(saved, f)
        self.assertFalse(verify_committed(self.replies, self.ledger, self.registry,
                                          T, "review", JOB,
                                          self.exec_id))


if __name__ == "__main__":
    unittest.main()
