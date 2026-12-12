import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from ux_memory import MemoryStore


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.conn.close)

    def write(self, value, *, verified):
        return self.store.upsert(
            scope="fixture", fact_key="preferred_theme", value=value,
            source="synthetic_fixture", verified=verified,
        )

    def test_unverified_write_keeps_verified_fact_in_default_restore(self):
        original = self.write("light", verified=True)
        self.write("dark", verified=False)
        latest_candidate = self.write("system", verified=False)

        self.assertEqual(self.store.restore_context(scope="fixture"), [original])
        self.assertEqual(
            self.store.restore_context(scope="fixture", include_unverified=True),
            [latest_candidate, original],
        )
        self.assertEqual(latest_candidate.version, 3)

    def test_correction_history_uses_the_verified_predecessor(self):
        self.write("light", verified=True)
        self.write("dark", verified=False)
        corrected = self.store.apply_user_correction(
            scope="fixture", fact_key="preferred_theme", new_value="system",
        )

        history = self.store.conn.execute(
            "SELECT old_value, new_value, source, reason FROM memory_history ORDER BY id"
        ).fetchall()
        self.assertEqual([tuple(row) for row in history], [
            (None, "light", "synthetic_fixture", "upsert"),
            ("light", "dark", "synthetic_fixture", "upsert"),
            ("light", "system", "user_explicit_correction", "user_correction"),
        ])
        conflicts = self.store.detect_conflicts(scope="fixture", fact_key="preferred_theme")
        self.assertEqual([(row["value"], row["status"], row["version"]) for row in conflicts], [
            ("light", "superseded", 1),
            ("dark", "superseded", 2),
            ("system", "fact", 3),
        ])
        self.assertEqual(
            self.store.restore_context(scope="fixture", include_unverified=True), [corrected],
        )

        self.write("dark", verified=False)
        self.assertEqual(self.store.restore_context(scope="fixture"), [corrected])

    def test_failed_history_write_rolls_back_the_correction(self):
        original = self.write("light", verified=True)
        self.store.conn.execute("""
            CREATE TRIGGER reject_correction_history BEFORE INSERT ON memory_history
            WHEN NEW.reason = 'user_correction'
            BEGIN
                SELECT RAISE(ABORT, 'fixture history write failure');
            END
        """)

        with self.assertRaises(sqlite3.IntegrityError):
            self.store.apply_user_correction(
                scope="fixture", fact_key="preferred_theme", new_value="dark",
            )

        self.assertEqual(self.store.restore_context(scope="fixture"), [original])
        self.store.conn.execute("DROP TRIGGER reject_correction_history")
        corrected = self.store.apply_user_correction(
            scope="fixture", fact_key="preferred_theme", new_value="dark",
        )
        self.assertEqual(corrected.version, 2)


if __name__ == "__main__":
    unittest.main()
