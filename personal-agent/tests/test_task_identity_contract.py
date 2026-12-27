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
