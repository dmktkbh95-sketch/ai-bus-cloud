"""Offline regressions for review-first admission; no external model calls."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent/server"))
from durable_task_queue import DurableQueue
from haru_dev_service import author_pause_reason, require_local_models, WorkerPrerequisite


class ReviewFirstTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue = DurableQueue(Path(tmp.name) / "tasks.db")
        self.scheduler = SimpleNamespace(author_models=("author",), review_model="review",
                                         available_author_models=("author",))

    def add_review(self, tid, due):
        with sqlite3.connect(self.queue.path) as db:
            db.execute("INSERT INTO tasks(id,state,review_after) VALUES(?,'awaiting_review',?)",
                       (tid, due))

    def test_default_preserves_missing_author_gate(self):
        with self.assertRaisesRegex(WorkerPrerequisite, "ollama_author_missing"):
            require_local_models(self.scheduler, inventory=lambda: {"review"})

    def test_reviewer_only_preserves_historical_author_roster(self):
        info = require_local_models(self.scheduler, inventory=lambda: {"review"},
                                    allow_review_only=True)
        self.assertTrue(info["reviewer_available"])
        self.assertEqual(info["available_authors"], [])
        self.assertEqual(self.scheduler.author_models, ("author",))
        self.assertEqual(author_pause_reason(self.queue, self.scheduler, 100),
                         "ollama_author_missing")

    def test_missing_reviewer_still_blocks_everything(self):
        with self.assertRaisesRegex(WorkerPrerequisite, "ollama_reviewer_missing"):
            require_local_models(self.scheduler, inventory=lambda: {"author"},
                                 allow_review_only=True)
        self.assertEqual(self.scheduler.available_author_models, ())

    def test_due_pressure_pauses_then_releases_author(self):
        self.add_review("one", 90)
        self.add_review("two", 100)
        self.add_review("deferred", 101)
        self.assertIsNone(author_pause_reason(self.queue, self.scheduler, 100))
        self.assertEqual(author_pause_reason(self.queue, self.scheduler, 101),
                         "review_backpressure")
        with sqlite3.connect(self.queue.path) as db:
            db.execute("UPDATE tasks SET review_after=150 WHERE id='one'")
        self.assertIsNone(author_pause_reason(self.queue, self.scheduler, 101))

    def test_query_is_read_only(self):
        for i in range(3):
            self.add_review(str(i), 100)
        with sqlite3.connect(self.queue.path) as db:
            before = db.execute("SELECT * FROM tasks ORDER BY id").fetchall()
        self.assertEqual(author_pause_reason(self.queue, self.scheduler, 100),
                         "review_backpressure")
        with sqlite3.connect(self.queue.path) as db:
            self.assertEqual(db.execute("SELECT * FROM tasks ORDER BY id").fetchall(), before)


if __name__ == "__main__":
    unittest.main()
