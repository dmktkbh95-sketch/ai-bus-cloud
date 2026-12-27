import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from canonical_fact_store import FactStore


class FactRevisionTypes(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = FactStore(Path(directory.name) / "fixture.db")
        self.store.put_verified("1", "2", "A", "fixture", "first", 0)

    def test_references_require_integer_revisions(self):
        for revision in (True, 1.0, "1", None, 0, -1):
            self.assertFalse(self.store.references_current("1", {"2": revision}))
        self.assertTrue(self.store.references_current("1", {"2": 1}))

    def test_no_sqlite_identity_coercion(self):
        self.assertFalse(self.store.references_current(1, {"2": 1}))
        self.assertFalse(self.store.references_current("1", {2: 1}))

    def test_malformed_collection_fails_closed(self):
        self.assertFalse(self.store.references_current("1", [("2", 1)]))

    def test_invalid_expected_cannot_replay_or_correct(self):
        for expected in (False, 0.0):
            with self.assertRaises(ValueError):
                self.store.put_verified("1", "2", "A", "fixture", "first", expected)
        for expected in (True, 1.0):
            with self.assertRaises(ValueError):
                self.store.put_verified("1", "2", "B", "fixture", "second", expected)
        self.assertEqual(self.store.current("1", "2")["value"], "A")


if __name__ == "__main__":
    unittest.main()
