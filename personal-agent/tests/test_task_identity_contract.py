import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from task_identity_contract import task_identity


class TaskIdentityContract(unittest.TestCase):
    def test_equivalent_text_has_one_identity(self):
        digest = task_identity(" Review   Queue\n")
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(digest, task_identity("review queue"))
        self.assertNotEqual(digest, task_identity("rebuild queue"))

    def test_blank_and_non_text_are_rejected(self):
        for value in (" ", "", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                task_identity(value)


class CrossChannelDedup(unittest.TestCase):
    def select(self, *rows):
        from task_identity_contract import unique_task_indices
        return unique_task_indices(rows, owner="fixture", namespaces={"app": "tasks", "chat": "tasks", "other": "notes"})

    def row(self, **changes):
        return dict({"owner": "fixture", "channel": "app", "external_id": "X", "text": "Review queue"}, **changes)

    def test_cross_channel_same_verified_id(self):
        first = self.row()
        self.assertEqual(self.select(first, self.row(channel="chat", text=" REVIEW   Queue ")), [0])
        self.assertEqual(first, self.row())

    def test_same_title_distinct_ids_or_namespaces(self):
        self.assertEqual(self.select(self.row(), self.row(external_id="x"), self.row(channel="other")), [0, 1, 2])

    def test_reject_untrusted_or_conflicting_input(self):
        for change in (dict(owner="other"), dict(channel="unknown", namespace="tasks"),
                       dict(external_id=" "), dict(external_id=1), dict(text="different")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.select(self.row(), self.row(**change))
