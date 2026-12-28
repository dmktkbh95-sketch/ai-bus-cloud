import json
import os
import tempfile
import unittest
import uuid

from haru_mailbox_done_registry import (
    ACCEPT_IDEMPOTENT, ACCEPT_NEW, REJECT_CONFLICT, REJECT_MALFORMED,
    DoneRegistry, classify_done,
)

D1 = "a" * 64
D2 = "b" * 64
E1 = str(uuid.uuid4())
E2 = str(uuid.uuid4())


class ClassifyDoneTest(unittest.TestCase):
    def test_new_accepted(self):
        self.assertEqual(classify_done(None, "job-1", E1, D1), ACCEPT_NEW)

    def test_same_execution_same_digest_idempotent(self):
        rec = {"execution_id": E1, "digest": D1}
        self.assertEqual(classify_done(rec, "job-1", E1, D1),
                         ACCEPT_IDEMPOTENT)

    def test_different_digest_conflict(self):
        rec = {"execution_id": E1, "digest": D1}
        self.assertEqual(classify_done(rec, "job-1", E1, D2),
                         REJECT_CONFLICT)

    def test_stale_execution_replay_conflict(self):
        rec = {"execution_id": E1, "digest": D1}
        self.assertEqual(classify_done(rec, "job-1", E2, D1),
                         REJECT_CONFLICT)

    def test_malformed_rejected(self):
        for job, exe, dig in [("", E1, D1), ("job 1", E1, D1),
                              ("job-1", "not-uuid", D1),
                              ("job-1", E1.upper(), D1),
                              ("job-1", E1, "xyz"), ("job-1", E1, None)]:
            self.assertEqual(classify_done(None, job, exe, dig),
                             REJECT_MALFORMED, (job, exe, dig))

    def test_corrupt_existing_conflict(self):
        self.assertEqual(classify_done("junk", "job-1", E1, D1),
                         REJECT_CONFLICT)


class DoneRegistryTest(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.path = os.path.join(self.dir, "done.json")

    def test_first_wins_and_persists(self):
        reg = DoneRegistry(self.path)
        self.assertEqual(reg.submit_done("job-1", E1, D1), ACCEPT_NEW)
        self.assertEqual(reg.submit_done("job-1", E1, D1),
                         ACCEPT_IDEMPOTENT)
        self.assertEqual(reg.submit_done("job-1", E2, D2),
                         REJECT_CONFLICT)
        reloaded = DoneRegistry(self.path)
        self.assertEqual(reloaded.submit_done("job-1", E1, D1),
                         ACCEPT_IDEMPOTENT)
        self.assertEqual(reloaded.submit_done("job-2", E2, D2), ACCEPT_NEW)
        with open(self.path) as fh:
            self.assertEqual(json.load(fh)["job-1"]["digest"], D1)

    def test_corrupt_file_fails_closed(self):
        with open(self.path, "w") as fh:
            fh.write("{broken")
        reg = DoneRegistry(self.path)
        self.assertEqual(reg.submit_done("job-1", E1, D1), REJECT_CONFLICT)

    def test_no_tmp_leftovers(self):
        reg = DoneRegistry(self.path)
        reg.submit_done("job-1", E1, D1)
        self.assertEqual(os.listdir(self.dir), ["done.json"])


if __name__ == "__main__":
    unittest.main()
