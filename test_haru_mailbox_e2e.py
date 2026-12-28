"""E2E: bound digest + atomic reply + done registry (isolated)."""
import json, os, tempfile, unittest, uuid
from haru_mailbox_atomic_reply import ALREADY_EXISTS, REJECT_MALFORMED, WRITTEN, write_reply
from haru_mailbox_bound_digest import bound_digest_v2, is_done_bound
from haru_mailbox_done_registry import (ACCEPT_IDEMPOTENT, ACCEPT_NEW, REJECT_CONFLICT,
                           DoneRegistry)

TOKEN = "a" * 24

class MailboxE2E(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp.name = os.path.realpath(self.tmp.name)
        self.replies = os.path.join(self.tmp.name, "replies")
        os.mkdir(self.replies)
        self.registry = DoneRegistry(os.path.join(self.tmp.name, "done.json"))
        self.job = "job-1"; self.execution = str(uuid.uuid4())
        self.result = {"answer": 42}
        self.digest = bound_digest_v2(TOKEN, "probe", self.job, self.execution, "ok", self.result)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, **kw):
        args = dict(job_id=self.job, execution_id=self.execution,
                    result_digest=self.digest)
        args.update(kw)
        return write_reply(self.replies, TOKEN, "probe", "ok",
                           self.result, **args)

    def test_full_pipeline_accept_then_idempotent(self):
        self.assertEqual(self._write(), WRITTEN)
        with open(os.path.join(self.replies, TOKEN + ".json")) as fh:
            reply = json.load(fh)
        self.assertTrue(is_done_bound(TOKEN, "probe", self.job,
                                      self.execution, reply, self.digest))
        self.assertEqual(self.registry.submit_done(
            self.job, self.execution, self.digest), ACCEPT_NEW)
        self.assertEqual(self.registry.submit_done(
            self.job, self.execution, self.digest), ACCEPT_IDEMPOTENT)

    def test_stale_execution_replay_rejected(self):
        self.assertEqual(self._write(), WRITTEN)
        self.registry.submit_done(self.job, self.execution, self.digest)
        stale = str(uuid.uuid4())
        stale_digest = bound_digest_v2(TOKEN, "probe", self.job, stale, "ok", self.result)
        self.assertEqual(self.registry.submit_done(
            self.job, stale, stale_digest), REJECT_CONFLICT)
        with open(os.path.join(self.replies, TOKEN + ".json")) as fh:
            reply = json.load(fh)
        self.assertFalse(is_done_bound(TOKEN, "probe", self.job,
                                       stale, reply, stale_digest))

    def test_partial_binding_rejected_and_no_file(self):
        self.assertEqual(write_reply(self.replies, TOKEN, "probe", "ok",
                                     self.result, job_id=self.job),
                         REJECT_MALFORMED)
        self.assertFalse(os.path.exists(
            os.path.join(self.replies, TOKEN + ".json")))

    def test_second_write_never_overwrites(self):
        self.assertEqual(self._write(), WRITTEN)
        self.assertEqual(self._write(), ALREADY_EXISTS)

if __name__ == "__main__":
    unittest.main()
