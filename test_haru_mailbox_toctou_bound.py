"""Execution-bound + TOCTOU + pinned-store + strict-validation tests.

Covers Dot's 8 adversarial counterexamples (LIVE BUS
HARU-20261228-0712-DOT-PR311-HOLD): stale registry/ledger
instances, symlinked replies dir, newline token/digest/job_id,
unpaired surrogate, unhashable kind -- plus directory replacement
races and stale-execution replay on the integrated commit path.
"""
import json
import os
import shutil
import tempfile
import unittest
import uuid

from haru_mailbox_bound_digest import (
    bound_digest_v2, haru_mailbox_bound_digest, is_done_bound,
    valid_job_id)
from haru_mailbox_commit import commit_reply, verify_committed
from haru_mailbox_done_registry import DoneRegistry
from haru_mailbox_expected_digest_ledger import ExpectedDigestLedger
from haru_mailbox_gate import (
    classify_request, result_digest, valid_digest, valid_token)
from haru_mailbox_pinned import PinnedJsonStore, StoreConflict

TOKEN = "0123456789abcdef01234567"
KIND = "probe"
JOB = "job-1"
RESULT = {"summary": "ok"}


class BoundCommitTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="mailbox-v2-"))
        self.replies = os.path.join(self.root, "replies")
        os.makedirs(self.replies)
        self.ledger = ExpectedDigestLedger(
            os.path.join(self.root, "ledger.json"))
        self.registry = DoneRegistry(os.path.join(self.root, "done.json"))
        self.exec_id = str(uuid.uuid4())

    def tearDown(self):
        self.ledger.close()
        self.registry.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def commit(self, **kw):
        args = dict(replies_dir=self.replies, ledger=self.ledger,
                    registry=self.registry, token=TOKEN, kind=KIND,
                    result=RESULT, job_id=JOB,
                    execution_id=self.exec_id)
        args.update(kw)
        return commit_reply(**args)

    def reply_file(self, base=None):
        return os.path.join(base or self.replies, TOKEN + ".json")

    def test_normal_commit_done_and_bound_fields(self):
        out = self.commit()
        self.assertTrue(out.done, out)
        with open(self.reply_file()) as fh:
            reply = json.load(fh)
        self.assertEqual(reply["job_id"], JOB)
        self.assertEqual(reply["execution_id"], self.exec_id)
        self.assertEqual(reply["digest_version"], 2)
        self.assertEqual(reply["result_digest"], out.digest)
        self.assertTrue(verify_committed(
            self.replies, self.ledger, self.registry, TOKEN, KIND, JOB, self.exec_id))

    def test_idempotent_retry_done(self):
        self.assertTrue(self.commit().done)
        out = self.commit()
        self.assertTrue(out.done)
        self.assertTrue(out.idempotent)

    def test_stale_execution_replay_rejected(self):
        self.assertTrue(self.commit().done)
        out = self.commit(execution_id=str(uuid.uuid4()))
        self.assertFalse(out.done)
        self.assertIn(out.reason, ("bound_conflict", "registry_conflict"))
        self.assertTrue(verify_committed(
            self.replies, self.ledger, self.registry, TOKEN, KIND, JOB, self.exec_id))

    def test_expected_digest_mismatch_no_write(self):
        out = self.commit(expected_bound_digest="0" * 64)
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "digest_mismatch")
        self.assertFalse(os.path.exists(self.reply_file()))
        self.assertIsNone(self.ledger.expected_bound(TOKEN, KIND))

    def test_partial_binding_no_write(self):
        for kw in ({"job_id": None}, {"execution_id": None},
                   {"job_id": None, "execution_id": None},
                   {"execution_id": "not-a-uuid"}):
            out = self.commit(**kw)
            self.assertFalse(out.done, kw)
            self.assertEqual(out.reason, "invalid_input", kw)
        self.assertFalse(os.path.exists(self.reply_file()))
        self.assertIsNone(self.ledger.expected_bound(TOKEN, KIND))

    def test_static_symlink_replies_dir_rejected(self):
        target = os.path.join(self.root, "target")
        os.makedirs(target)
        link = os.path.join(self.root, "link-replies")
        os.symlink(target, link)
        out = self.commit(replies_dir=link)
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "unsafe_path")
        self.assertEqual(os.listdir(target), [])

    def test_parent_symlink_rejected(self):
        real_parent = os.path.join(self.root, "real")
        os.makedirs(os.path.join(real_parent, "replies"))
        link_parent = os.path.join(self.root, "link-parent")
        os.symlink(real_parent, link_parent)
        out = self.commit(replies_dir=os.path.join(link_parent, "replies"))
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "unsafe_path")
        self.assertEqual(os.listdir(os.path.join(real_parent, "replies")),
                         [])

    def test_replacement_after_pin_aborts_before_write(self):
        orig = os.path.join(self.root, "replies.orig")

        def swap():
            os.rename(self.replies, orig)
            os.makedirs(self.replies)

        out = self.commit(_after_pin_hook=swap)
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "directory_replaced")
        self.assertEqual(os.listdir(self.replies), [])
        self.assertEqual(os.listdir(orig), [])
        self.assertIsNone(self.ledger.expected_bound(TOKEN, KIND))

    def test_replacement_after_publish_never_writes_substitute(self):
        orig = os.path.join(self.root, "replies.orig")

        def swap():
            os.rename(self.replies, orig)
            os.makedirs(self.replies)

        out = self.commit(_after_publish_hook=swap)
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "directory_replaced")
        self.assertEqual(os.listdir(self.replies), [])
        self.assertTrue(os.path.exists(self.reply_file(orig)))

    def test_parent_replacement_after_publish_blocked(self):
        parent = os.path.join(self.root, "parent")
        replies = os.path.join(parent, "replies")
        os.makedirs(replies)
        orig_parent = os.path.join(self.root, "parent.orig")

        def swap():
            os.rename(parent, orig_parent)
            os.makedirs(replies)

        out = self.commit(replies_dir=replies, _after_publish_hook=swap)
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "directory_replaced")
        self.assertEqual(os.listdir(replies), [])
        self.assertTrue(os.path.exists(
            os.path.join(orig_parent, "replies", TOKEN + ".json")))

    def test_legacy_unbound_existing_is_conflict_not_done(self):
        legacy = {"token": TOKEN, "kind": KIND, "status": "ok",
                  "error_code": None, "result": RESULT}
        with open(self.reply_file(), "w") as fh:
            json.dump(legacy, fh)
        out = self.commit()
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "conflict_existing_reply")
        with open(self.reply_file()) as fh:
            self.assertEqual(json.load(fh), legacy)

    def test_existing_symlink_reply_rejected(self):
        elsewhere = os.path.join(self.root, "elsewhere.json")
        with open(elsewhere, "w") as fh:
            fh.write("{}")
        os.symlink(elsewhere, self.reply_file())
        out = self.commit()
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "existing_reply_symlink")

    def test_error_reply_saved_never_done(self):
        out = self.commit(result=None, status="error",
                          error_code="runtime_error")
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "error_reply_saved")
        with open(self.reply_file()) as fh:
            reply = json.load(fh)
        self.assertEqual(reply["execution_id"], self.exec_id)
        self.assertNotIn("result_digest", reply)

    def test_registry_conflict_blocks_before_write(self):
        digest = bound_digest_v2(TOKEN, KIND, JOB, self.exec_id,
                                 "ok", RESULT)
        self.registry.submit_done(JOB, str(uuid.uuid4()), digest)
        out = self.commit()
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "registry_conflict")
        self.assertFalse(os.path.exists(self.reply_file()))

    def test_tampered_result_fails_verify(self):
        self.assertTrue(self.commit().done)
        with open(self.reply_file()) as fh:
            reply = json.load(fh)
        reply["result"] = {"summary": "substituted"}
        with open(self.reply_file(), "w") as fh:
            json.dump(reply, fh)
        self.assertFalse(verify_committed(
            self.replies, self.ledger, self.registry, TOKEN, KIND, JOB, self.exec_id))

    def test_wrong_execution_fails_verify(self):
        self.assertTrue(self.commit().done)
        self.assertFalse(verify_committed(
            self.replies, self.ledger, self.registry, TOKEN, KIND, JOB,
            str(uuid.uuid4())))


class StrictValidationTest(unittest.TestCase):
    """Dot counterexamples 4-8: newline suffixes, surrogate,
    unhashable kind. All fail closed, none raise."""

    def test_newline_suffixes_rejected(self):
        self.assertFalse(valid_token(TOKEN + "\n"))
        self.assertFalse(valid_digest("a" * 64 + "\n"))
        self.assertFalse(valid_job_id("job-1\n"))
        self.assertIsNone(bound_digest_v2(
            TOKEN + "\n", KIND, JOB, str(uuid.uuid4()), "ok", RESULT))
        self.assertIsNone(haru_mailbox_bound_digest(
            "job-1\n", str(uuid.uuid4()), "ok", RESULT))

    def test_unpaired_surrogate_fail_closed(self):
        self.assertIsNone(result_digest({"v": "\ud800"}))
        self.assertIsNone(bound_digest_v2(
            TOKEN, KIND, JOB, str(uuid.uuid4()), "ok", {"v": "\ud800"}))

    def test_unhashable_kind_fail_closed(self):
        self.assertEqual(classify_request(TOKEN, ["probe"], 0, 0),
                         "invalid_kind")
        self.assertEqual(classify_request(TOKEN, {"k": 1}, 0, 0),
                         "invalid_kind")
        self.assertFalse(is_done_bound(
            TOKEN, ["probe"], JOB, str(uuid.uuid4()), {}, "a" * 64))

    def test_v1_digest_not_done(self):
        exec_id = str(uuid.uuid4())
        v1 = haru_mailbox_bound_digest(JOB, exec_id, "ok", RESULT)
        reply = {"token": TOKEN, "kind": KIND, "job_id": JOB,
                 "execution_id": exec_id, "status": "ok",
                 "error_code": None, "result": RESULT,
                 "result_digest": v1}
        self.assertFalse(is_done_bound(TOKEN, KIND, JOB, exec_id,
                                       reply, v1))


class PinnedStoreTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="pinned-"))
        self.store = PinnedJsonStore(self.root, "store.json")

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_record_idempotent_conflict(self):
        def rec(entry):
            def op(data):
                existing = data.get("k")
                if existing is not None:
                    if existing != entry:
                        raise StoreConflict("conflict")
                    return "idempotent"
                data["k"] = entry
                return "recorded"
            return self.store.transact(op)
        self.assertEqual(rec({"v": 1}), "recorded")
        self.assertEqual(rec({"v": 1}), "idempotent")
        with self.assertRaises(StoreConflict):
            rec({"v": 2})
        self.assertEqual(self.store.read(), {"k": {"v": 1}})

    def test_symlink_store_file_rejected(self):
        outside = os.path.join(self.root, "outside.json")
        with open(outside, "w") as fh:
            fh.write("{}")
        os.symlink(outside, os.path.join(self.root, "store.json"))
        with self.assertRaises(StoreConflict):
            self.store.read()
        with open(outside) as fh:
            self.assertEqual(fh.read(), "{}")

    def test_symlink_parent_rejected(self):
        link = os.path.join(self.root, "link")
        os.symlink(self.root, link)
        with self.assertRaises(OSError):
            PinnedJsonStore(link, "s.json")

    def test_directory_replacement_blocked(self):
        self.store.transact(lambda d: d.update({"k": 1}))
        orig = os.path.join(self.root, "orig")
        moved = os.path.join(os.path.dirname(self.root),
                             os.path.basename(self.root) + ".orig")
        os.rename(self.root, moved)
        os.makedirs(self.root)
        try:
            with self.assertRaises(StoreConflict):
                self.store.read()
            self.assertEqual(os.listdir(self.root), [])
            self.assertTrue(os.path.exists(
                os.path.join(moved, "store.json")))
        finally:
            shutil.rmtree(self.root, ignore_errors=True)
            os.rename(moved, self.root)

    def test_corrupt_fail_closed(self):
        with open(os.path.join(self.root, "store.json"), "w") as fh:
            fh.write("{broken")
        with self.assertRaises(StoreConflict):
            self.store.read()

    def test_bad_name_rejected(self):
        for bad in ("", "../x.json", "a/b.json", ".", ".."):
            with self.assertRaises(StoreConflict):
                PinnedJsonStore(self.root, bad)


if __name__ == "__main__":
    unittest.main()


class ReviewFixTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="review-fix-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_shared_registry_instance_threads_first_wins(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        registry = DoneRegistry(os.path.join(self.root, "done.json"))
        barrier = Barrier(2)
        execs = [str(uuid.uuid4()), str(uuid.uuid4())]

        def submit(exe):
            barrier.wait()
            return registry.submit_done(JOB, exe, "a" * 64)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, execs))
        self.assertCountEqual(results, ["accept_new", "reject_conflict"])
        registry.close()

    def test_store_size_limit_refuses_before_replace(self):
        import haru_mailbox_pinned as pinned
        store = PinnedJsonStore(self.root, "store.json")
        store.transact(lambda d: d.update({"k": "v"}))
        original = pinned.MAX_STORE_BYTES
        pinned.MAX_STORE_BYTES = 16
        try:
            with self.assertRaises(StoreConflict):
                store.transact(lambda d: d.update({"big": "x" * 100}))
        finally:
            pinned.MAX_STORE_BYTES = original
        self.assertEqual(store.read(), {"k": "v"})  # prior records intact
        store.close()

    def test_empty_results_never_done(self):
        ledger = ExpectedDigestLedger(os.path.join(self.root, "l.json"))
        registry = DoneRegistry(os.path.join(self.root, "d.json"))
        replies = os.path.join(self.root, "replies")
        for result in (False, 0, "   ", "", [], {}):
            out = commit_reply(replies, ledger, registry, TOKEN, KIND,
                               result, job_id=JOB,
                               execution_id=str(uuid.uuid4()))
            self.assertFalse(out.done, result)
            self.assertEqual(out.reason, "invalid_input", result)
        self.assertFalse(os.path.exists(replies))
        ledger.close()
        registry.close()


class ReviewFix2Test(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="review-fix2-"))
        self.replies = os.path.join(self.root, "replies")
        self.ledger = ExpectedDigestLedger(os.path.join(self.root, "l.json"))
        self.registry = DoneRegistry(os.path.join(self.root, "d.json"))

    def tearDown(self):
        self.ledger.close()
        self.registry.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_registry_loser_never_verifies(self):
        winner_exec, loser_exec = str(uuid.uuid4()), str(uuid.uuid4())
        loser_token = "b" * 24
        out = commit_reply(self.replies, self.ledger, self.registry,
                           TOKEN, KIND, "done", job_id=JOB,
                           execution_id=winner_exec)
        self.assertTrue(out.done, out)
        out = commit_reply(self.replies, self.ledger, self.registry,
                           loser_token, KIND, "done", job_id=JOB,
                           execution_id=loser_exec)
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "registry_conflict")
        self.assertTrue(verify_committed(
            self.replies, self.ledger, self.registry, TOKEN, KIND,
            JOB, winner_exec))
        self.assertFalse(verify_committed(
            self.replies, self.ledger, self.registry, loser_token,
            KIND, JOB, loser_exec))

    def test_non_ascii_digest_fails_closed_not_crash(self):
        exec_id = str(uuid.uuid4())
        out = commit_reply(self.replies, self.ledger, self.registry,
                           TOKEN, KIND, "done", job_id=JOB,
                           execution_id=exec_id,
                           expected_bound_digest="é")
        self.assertFalse(out.done)
        self.assertEqual(out.reason, "digest_mismatch")
        out = commit_reply(self.replies, self.ledger, self.registry,
                           TOKEN, KIND, "done", job_id=JOB,
                           execution_id=exec_id)
        self.assertTrue(out.done, out)
        path = os.path.join(self.replies, TOKEN + ".json")
        with open(path) as fh:
            reply = json.load(fh)
        reply["result_digest"] = "é"
        with open(path, "w") as fh:
            json.dump(reply, fh)
        self.assertFalse(verify_committed(
            self.replies, self.ledger, self.registry, TOKEN, KIND,
            JOB, exec_id))
        out = commit_reply(self.replies, self.ledger, self.registry,
                           TOKEN, KIND, "done", job_id=JOB,
                           execution_id=exec_id)
        self.assertFalse(out.done)  # rejected, not a crash


class ReviewFix3Test(unittest.TestCase):
    def test_error_reply_retry_different_body_conflicts(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="review-fix3-"))
        try:
            replies = os.path.join(root, "replies")
            ledger = ExpectedDigestLedger(os.path.join(root, "l.json"))
            registry = DoneRegistry(os.path.join(root, "d.json"))
            exec_id = str(uuid.uuid4())
            kwargs = dict(job_id=JOB, execution_id=exec_id,
                          status="error", error_code="boom")
            out = commit_reply(replies, ledger, registry, TOKEN, KIND,
                               {"detail": "first"}, **kwargs)
            self.assertEqual(out.reason, "error_reply_saved")
            out = commit_reply(replies, ledger, registry, TOKEN, KIND,
                               {"detail": "first"}, **kwargs)
            self.assertEqual(out.reason, "error_reply_saved")
            self.assertTrue(out.idempotent)
            out = commit_reply(replies, ledger, registry, TOKEN, KIND,
                               {"detail": "different"}, **kwargs)
            self.assertFalse(out.done)
            self.assertEqual(out.reason, "conflict_existing_reply")
            ledger.close()
            registry.close()
        finally:
            shutil.rmtree(root, ignore_errors=True)
