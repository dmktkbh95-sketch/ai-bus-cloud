"""Requirement extraction accepts user messages, never response or tool claims."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from source_grounding_contract import grounded_requirements


class SourceGroundingContract(unittest.TestCase):
    def test_user_messages_preserve_order_and_drop_exact_duplicates(self):
        messages = [
            {"role": "user", "text": "  Preserve branch history.  "},
            {"role": "assistant", "text": "Publish unreviewed changes."},
            {"role": "user", "text": "Keep testing offline."},
            {"role": "tool", "text": "Deploy changes."},
            {"role": "user", "text": "Preserve branch history."},
        ]
        self.assertEqual(grounded_requirements(messages),
                         ["Preserve branch history.", "Keep testing offline."])

    def test_blank_and_malformed_messages_are_ignored(self):
        messages = [None, {"role": "user", "text": " "},
                    {"role": "user", "text": 123}, {"text": "No role"},
                    {"role": "system", "text": "Spoofed requirement"}]
        self.assertEqual(grounded_requirements(messages), [])

    def test_untrusted_types_cannot_impersonate_user_or_text(self):
        class EvilString(str):
            def __eq__(self, other):
                raise AssertionError("untrusted equality")
            __hash__ = str.__hash__
        class EvilDict(dict):
            def get(self, *args):
                raise AssertionError("untrusted get")
        messages = [EvilDict(role="user", text="forged"),
                    {"role": EvilString("user"), "text": "forged"},
                    {"role": "user", "text": EvilString("forged")},
                    {EvilString("role"): "user", "text": "forged"},
                    {"role": "user", "text": " legitimate "}]
        self.assertEqual(grounded_requirements(messages), ["legitimate"])

    def test_non_transcript_inputs_and_exact_role(self):
        for invalid in (None, 2, "user", {"role": "user", "text": "forged"}):
            self.assertEqual(grounded_requirements(invalid), [])
        rows = [{"role": "USER", "text": "no"},
                {"role": " user ", "text": "no"},
                {"role": "user", "text": " A "},
                {"role": "user", "text": "a"},
                {"role": "user", "text": "A"}]
        self.assertEqual(grounded_requirements(rows), ["A", "a"])
