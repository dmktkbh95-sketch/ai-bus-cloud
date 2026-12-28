import unittest
import uuid

from haru_mailbox_bound_digest import (bound_digest_v2, haru_mailbox_bound_digest,
                                    is_done_bound, valid_execution_id)

TOKEN = "a" * 24
JOB = "job-20261227-001"
EXEC = str(uuid.uuid4())
EXEC_OLD = str(uuid.uuid4())
RESULT = {"summary": "ok", "n": 1}


def reply(**over):
    r = {"token": TOKEN, "kind": "review", "job_id": JOB,
         "execution_id": EXEC, "status": "ok", "error_code": None,
         "result": dict(RESULT), "digest_version": 2,
         "result_digest": bound_digest_v2(TOKEN, "review", JOB, EXEC,
                                          "ok", RESULT)}
    r.update(over)
    return r


class BoundDigestTest(unittest.TestCase):
    def setUp(self):
        self.expected = bound_digest_v2(TOKEN, "review", JOB, EXEC, "ok", RESULT)
        self.assertIsNotNone(self.expected)

    def test_current_execution_accepted(self):
        self.assertTrue(is_done_bound(TOKEN, "review", JOB, EXEC,
                                      reply(), self.expected))

    def test_stale_execution_replay_rejected(self):
        # Previous execution's reply, same token/status/result.
        old_digest = bound_digest_v2(TOKEN, "review", JOB, EXEC_OLD, "ok", RESULT)
        self.assertNotEqual(old_digest, self.expected)
        self.assertFalse(is_done_bound(
            TOKEN, "review", JOB, EXEC,
            reply(execution_id=EXEC_OLD), self.expected))
        # Even with execution_id field forged to current, a digest
        # bound to the old execution must not validate.
        self.assertFalse(is_done_bound(TOKEN, "review", JOB, EXEC,
                                       reply(), old_digest))

    def test_other_job_rejected(self):
        other = bound_digest_v2(TOKEN, "review", "job-other", EXEC, "ok", RESULT)
        self.assertFalse(is_done_bound(TOKEN, "review", JOB, EXEC,
                                       reply(), other))
        self.assertFalse(is_done_bound(TOKEN, "review", JOB, EXEC,
                                       reply(job_id="job-other"),
                                       self.expected))

    def test_substituted_result_rejected(self):
        self.assertFalse(is_done_bound(
            TOKEN, "review", JOB, EXEC,
            reply(result={"summary": "tampered", "n": 1}), self.expected))

    def test_status_bound(self):
        self.assertIsNone(bound_digest_v2(TOKEN, "review", JOB, EXEC, "error", RESULT))
        self.assertFalse(is_done_bound(TOKEN, "review", JOB, EXEC,
                                       reply(status="error"),
                                       self.expected))

    def test_execution_id_canonical_uuid4_only(self):
        self.assertTrue(valid_execution_id(EXEC))
        self.assertFalse(valid_execution_id(EXEC.upper()))
        self.assertFalse(valid_execution_id(EXEC.replace("-", "")))
        self.assertFalse(valid_execution_id("{" + EXEC + "}"))
        self.assertFalse(valid_execution_id(str(uuid.uuid1())))
        self.assertFalse(valid_execution_id(12345))

    def test_missing_expected_digest_fail_closed(self):
        self.assertFalse(is_done_bound(TOKEN, "review", JOB, EXEC,
                                       reply(), None))
        self.assertFalse(is_done_bound(TOKEN, "review", JOB, EXEC,
                                       reply(), "zz"))

    def test_dict_key_order_irrelevant(self):
        reordered = {"n": 1, "summary": "ok"}
        self.assertEqual(bound_digest_v2(TOKEN, "review", JOB, EXEC, "ok", reordered),
                         self.expected)


if __name__ == "__main__":
    unittest.main()
