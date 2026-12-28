import json
import os
import tempfile
import unittest

from haru_mailbox_atomic_reply import (ALREADY_EXISTS, REJECT_MALFORMED,
                          REJECT_UNSAFE_PATH, WRITTEN, write_reply)

TOKEN = "a" * 24


class AtomicReplyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_write_then_read_canonical(self):
        self.assertEqual(write_reply(self.dir, TOKEN, "probe", "ok",
                                     {"b": 1, "a": 2}), WRITTEN)
        with open(os.path.join(self.dir, TOKEN + ".json"), "rb") as fh:
            payload = json.loads(fh.read().decode("utf-8"))
        self.assertEqual(payload["token"], TOKEN)
        self.assertEqual(payload["result"], {"a": 2, "b": 1})
        self.assertEqual(os.listdir(self.dir), [TOKEN + ".json"])

    def test_second_write_never_overwrites(self):
        write_reply(self.dir, TOKEN, "probe", "ok", {"v": 1})
        self.assertEqual(write_reply(self.dir, TOKEN, "probe", "ok",
                                     {"v": 2}), ALREADY_EXISTS)
        with open(os.path.join(self.dir, TOKEN + ".json")) as fh:
            self.assertEqual(json.load(fh)["result"], {"v": 1})

    def test_bad_token_and_traversal_rejected(self):
        for bad in ("../" + "a" * 21, "A" * 24, "a" * 23, "a" * 25, "", None):
            self.assertEqual(write_reply(self.dir, bad, "probe", "ok", {"v": 1}),
                             REJECT_MALFORMED)
        self.assertEqual(os.listdir(self.dir), [])

    def test_execution_kind_and_bad_status_rejected(self):
        self.assertEqual(write_reply(self.dir, TOKEN, "execute", "ok", {"v": 1}),
                         REJECT_MALFORMED)
        self.assertEqual(write_reply(self.dir, TOKEN, "probe", "error", {"v": 1}),
                         REJECT_MALFORMED)
        self.assertEqual(write_reply(self.dir, TOKEN, "probe", "ok", None),
                         REJECT_MALFORMED)

    def test_unserializable_and_nan_rejected(self):
        self.assertEqual(write_reply(self.dir, TOKEN, "probe", "ok",
                                     {"v": float("nan")}), REJECT_MALFORMED)
        self.assertEqual(write_reply(self.dir, TOKEN, "probe", "ok",
                                     {"v": object()}), REJECT_MALFORMED)
        self.assertEqual(os.listdir(self.dir), [])

    def test_symlinked_dir_rejected(self):
        link = os.path.join(self.dir, "link")
        os.symlink(self.dir, link)
        self.assertEqual(write_reply(link, TOKEN, "probe", "ok", {"v": 1}),
                         REJECT_UNSAFE_PATH)

    def test_missing_dir_rejected(self):
        self.assertEqual(write_reply(os.path.join(self.dir, "nope"), TOKEN,
                                     "probe", "ok", {"v": 1}),
                         REJECT_UNSAFE_PATH)

    def test_preexisting_symlink_target_not_followed(self):
        outside = os.path.join(self.dir, "outside.json")
        with open(outside, "w") as fh:
            fh.write("keep")
        os.symlink(outside, os.path.join(self.dir, TOKEN + ".json"))
        self.assertEqual(write_reply(self.dir, TOKEN, "probe", "ok", {"v": 1}),
                         ALREADY_EXISTS)
        with open(outside) as fh:
            self.assertEqual(fh.read(), "keep")


if __name__ == "__main__":
    unittest.main()
