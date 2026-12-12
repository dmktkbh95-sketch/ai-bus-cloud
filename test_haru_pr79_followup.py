"""Gemini PR79 follow-up: regressions against the actual host queue."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from durable_task_queue import DurableQueue

HEAD = "a" * 40
URL = "https://github.com/example/repo/pull/1"


class PR79FollowupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q = DurableQueue(Path(tmp.name) / "queue.db")

    def admit(self, path):
        return self.q.admit([{"id": "t", "state": "candidate", "paths": [path]}], {"t"}, set())

    def review_fixture(self, **changes):
        self.admit("src/app.py")
        self.assertEqual(self.q.claim("w", 100), ("t", 1))
        receipt = dict({"commit_sha": HEAD, "pr_url": URL, "author": "gpt-author"}, **changes)
        self.assertTrue(self.q.finish("t", "w", 1, 101, receipt))
        return receipt

    def test_reserved_digest_namespace_is_exact(self):
        for bad in ("zip:123", "zip:" + "A"*64, "zip:" + "a"*63):
            with self.assertRaises(ValueError):
                self.admit(bad)
        self.assertEqual(self.admit("zip:" + "a"*64), ["t"])

    def test_protected_path_aliases_are_blocked(self):
        for path in (".git/config", ".GIT/config", ".github/workflows/ci.yml",
                     "sub/CONTROL_PLANE/policy.json", "control_plane/state.db"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.admit(path)
        self.assertEqual(self.admit("src/git_utils.py"), ["t"])

    def test_known_author_cannot_self_review(self):
        self.review_fixture()
        self.assertFalse(self.q.review("t", True, "fixture", commit_sha=HEAD,
                                      pr_url=URL, reviewer=" GPT-AUTHOR "))
        self.assertTrue(self.q.review("t", True, "fixture", commit_sha=HEAD,
                                     pr_url=URL, reviewer="gemini-reviewer"))

    def test_invalid_sha_even_if_receipt_matches(self):
        self.review_fixture(commit_sha="abc")
        self.assertFalse(self.q.review("t", True, "fixture", commit_sha="abc",
                                      pr_url=URL, reviewer="gemini-reviewer"))

    def test_malformed_model_receipt_does_not_raise_or_approve(self):
        self.review_fixture(model="invalid")
        self.assertFalse(self.q.review("t", True, "fixture", commit_sha=HEAD,
                                      pr_url=URL, reviewer="gemini-reviewer"))

    def test_model_author_cannot_self_review(self):
        self.review_fixture(model={"model": "gemini"})
        self.assertFalse(self.q.review("t", True, "fixture", commit_sha=HEAD,
                                      pr_url=URL, reviewer="GEMINI"))


if __name__ == "__main__":
    unittest.main()
