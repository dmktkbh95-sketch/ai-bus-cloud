import os
import tempfile
import unittest
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from haru_mailbox_bound_digest import bound_digest_v2
from haru_mailbox_commit import commit_reply, verify_committed
from haru_mailbox_done_registry import DoneRegistry, ACCEPT_NEW, REJECT_CONFLICT
from haru_mailbox_expected_digest_ledger import ExpectedDigestLedger, DigestConflict

A, B = "a" * 24, "b" * 24
D1, D2 = "a" * 64, "b" * 64
E1, E2 = str(uuid.uuid4()), str(uuid.uuid4())
JOB = "job-1"


def bound(token, value, exec_id=E1):
    return bound_digest_v2(token, "review", JOB, exec_id, "ok", value)


class PostMergeRegression(unittest.TestCase):
    def test_done_stale_instances_first_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(os.path.realpath(tmp)) / "done.json"
            a, b = DoneRegistry(path), DoneRegistry(path)
            self.assertEqual(a.submit_done("job-a", E1, D1), ACCEPT_NEW)
            self.assertEqual(b.submit_done("job-a", E2, D2), REJECT_CONFLICT)
            self.assertEqual(b.submit_done("job-b", E2, D2), ACCEPT_NEW)
            self.assertEqual(DoneRegistry(path).submit_done(
                "job-a", E2, D2), REJECT_CONFLICT)

    def test_done_concurrent_first_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(os.path.realpath(tmp)) / "done.json"
            a, b = DoneRegistry(path), DoneRegistry(path)
            barrier = Barrier(2)

            def submit(reg, exe, digest):
                barrier.wait()
                return reg.submit_done("job-a", exe, digest)

            with ThreadPoolExecutor(2) as pool:
                first = pool.submit(submit, a, E1, D1)
                second = pool.submit(submit, b, E2, D2)
                self.assertCountEqual([first.result(), second.result()],
                                      [ACCEPT_NEW, REJECT_CONFLICT])

    def test_ledger_stale_instances_preserve_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(os.path.realpath(tmp)) / "digests.json"
            a, b = ExpectedDigestLedger(path), ExpectedDigestLedger(path)
            a.record_bound(A, "review", JOB, E1, bound(A, "first"))
            b.record_bound(B, "review", JOB, E1, bound(B, "second"))
            self.assertEqual(b.expected_digest(A, "review"),
                             bound(A, "first"))
            self.assertEqual(a.expected_digest(B, "review"),
                             bound(B, "second"))
            with self.assertRaises(DigestConflict):
                a.record_bound(B, "review", JOB, E1, bound(B, "forged"))
            self.assertEqual(
                ExpectedDigestLedger(path).expected_digest(A, "review"),
                bound(A, "first"))

    def test_ledger_concurrent_first_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(os.path.realpath(tmp)) / "digests.json"
            a, b = ExpectedDigestLedger(path), ExpectedDigestLedger(path)
            barrier = Barrier(2)

            def record(ledger, value):
                barrier.wait()
                try:
                    ledger.record_bound(A, "review", JOB, E1,
                                        bound(A, value))
                    return value
                except DigestConflict:
                    return None

            with ThreadPoolExecutor(2) as pool:
                first = pool.submit(record, a, "first")
                second = pool.submit(record, b, "second")
                results = [first.result(), second.result()]
            self.assertEqual(results.count(None), 1)
            winner = next(v for v in results if v is not None)
            self.assertEqual(
                ExpectedDigestLedger(path).expected_digest(A, "review"),
                bound(A, winner))

    def test_corruption_after_open_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(os.path.realpath(tmp)) / "digests.json"
            ledger = ExpectedDigestLedger(path)
            ledger.record_bound(A, "review", JOB, E1, bound(A, "first"))
            path.write_text("{broken", encoding="utf-8")
            self.assertIsNone(ledger.expected_digest(A, "review"))
            from haru_mailbox_expected_digest_ledger import LedgerCorrupt
            with self.assertRaises(LedgerCorrupt):
                ledger.record_bound(B, "review", JOB, E1,
                                    bound(B, "second"))
            self.assertEqual(path.read_text(encoding="utf-8"), "{broken")

    def test_commit_symlink_directory_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.path.realpath(tmp))
            target = root / "target"
            target.mkdir()
            alias = root / "replies"
            alias.symlink_to(target, target_is_directory=True)
            ledger = ExpectedDigestLedger(root / "ledger.json")
            registry = DoneRegistry(root / "done.json")
            out = commit_reply(alias, ledger, registry, A, "review",
                               "done", job_id=JOB, execution_id=E1)
            self.assertFalse(out.done)
            self.assertEqual(list(target.iterdir()), [])
            self.assertIsNone(ledger.expected_digest(A, "review"))

    def test_verify_symlink_directory_never_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.path.realpath(tmp))
            target = root / "target"
            ledger = ExpectedDigestLedger(root / "ledger.json")
            registry = DoneRegistry(root / "done.json")
            out = commit_reply(target, ledger, registry, A, "review",
                               "done", job_id=JOB, execution_id=E1)
            self.assertTrue(out.done, out)
            alias = root / "replies"
            alias.symlink_to(target, target_is_directory=True)
            self.assertFalse(verify_committed(
                alias, ledger, registry, A, "review", JOB, E1))
            self.assertTrue(verify_committed(
                target, ledger, registry, A, "review", JOB, E1))


if __name__ == "__main__":
    unittest.main()
