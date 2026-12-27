"""UX-04-3. Synthetic checkpoints only."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from deferred_followup import checkpoint, resume_candidates


class FollowupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "fixture.sqlite"
        self.row = dict(owner="a", task_id="task", due_utc=100, revision=2,
                        approved=True, lease_generation=3)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)

    def resume(self, **changes):
        return resume_candidates(self.db, "a", [dict(self.row, **changes)], now_utc=100)

    def test_empty_inventory_rollback_and_order(self):
        self.assertEqual(self.resume(), [])
        checkpoint(self.db, self.row)
        self.db.rollback()
        self.assertEqual(self.resume(), [])
        earlier = dict(self.row, task_id="earlier", due_utc=90)
        for row in (self.row, earlier, dict(self.row, owner="b")):
            checkpoint(self.db, row)
        self.assertEqual(resume_candidates(self.db, "a", [self.row, earlier], now_utc=100),
                         ["earlier", "task"])

    def test_restart_and_due_boundary(self):
        checkpoint(self.db, self.row)
        self.db.commit()
        self.db.close()
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.assertEqual(resume_candidates(self.db, "a", [self.row], now_utc=99), [])
        self.assertEqual(self.resume(), ["task"])
        self.assertEqual(self.resume(), ["task"])

    def test_revalidate_after_restart(self):
        checkpoint(self.db, self.row)
        for change in (dict(approved=False), dict(approved=1), dict(owner="b"),
                       dict(revision=3), dict(due_utc=99), dict(lease_generation=4)):
            with self.subTest(change=change):
                self.assertEqual(self.resume(**change), [])
        for snapshot in ([], [self.row, self.row], [self.row, dict(self.row, approved=False)]):
            self.assertEqual(resume_candidates(self.db, "a", snapshot, now_utc=101), [])

    def test_malformed_same_owner_task_id_blocks_resume(self):
        checkpoint(self.db, self.row)
        for invalid in (None, "", " task ", 42, True):
            malformed = dict(self.row, task_id=invalid)
            for rows in ([self.row, malformed], [malformed, self.row]):
                with self.subTest(invalid=invalid):
                    self.assertEqual(resume_candidates(self.db, "a", rows, now_utc=100), [])
        unrelated = dict(self.row, owner="b", task_id=None)
        self.assertEqual(resume_candidates(self.db, "a", [self.row, unrelated], now_utc=100),
                         ["task"])
        self.assertEqual(resume_candidates(self.db, "b", [dict(self.row, owner="b")],
                                           now_utc=100), [])

    def test_idempotent_and_immutable_revision(self):
        checkpoint(self.db, self.row)
        checkpoint(self.db, self.row)
        for change in (dict(due_utc=90), dict(revision=1), dict(approved=False),
                       dict(due_utc=True), dict(revision=True), dict(lease_generation=0)):
            with self.assertRaises(ValueError):
                checkpoint(self.db, dict(self.row, **change))
        self.assertEqual(self.resume(), ["task"])
        checkpoint(self.db, dict(self.row, revision=3))
        self.assertEqual(self.resume(), [])
        self.assertEqual(self.resume(revision=3), ["task"])


if __name__ == "__main__":
    unittest.main()
