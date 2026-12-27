import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

import unittest
from ux_source_grounding import Message, instruction_candidates, validate_citation
from ux_style_policy import resolve_style
class UXTests(unittest.TestCase):
    def test_assistant_claim_excluded(self):
        messages=[Message("1","assistant","completed"),Message("2","user","do task")]
        result=instruction_candidates(messages)
        self.assertEqual(len(result),1)
        self.assertFalse(result[0]["authorized"])
        self.assertTrue(validate_citation(result[0],messages))
        self.assertFalse(validate_citation({"source_id":"1","text":"completed"},messages))
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            instruction_candidates([Message("1","user","a"),Message("1","user","b")])
    def test_style(self):
        self.assertEqual(resolve_style({"detail":"brief"}).detail,"brief")
        with self.assertRaises(ValueError):
            resolve_style({"send_email":True})

    def test_ambiguous_source_across_roles_or_revisions(self):
        user = Message("u", "user", "original")
        citation = {"source_id": "u", "text": "original"}
        for other in (Message("u", "assistant", "claim"),
                      Message("u", "user", "changed"), user):
            for rows in ([user, other], [other, user]):
                self.assertFalse(validate_citation(citation, rows))
                with self.assertRaises(ValueError):
                    instruction_candidates(rows)

    def test_blank_evidence_is_not_citable(self):
        for key, text in ((" ", "task"), ("u", "  "), (1, "task")):
            rows = [Message(key, "user", text)]
            self.assertFalse(validate_citation({"source_id": key, "text": text}, rows))
            self.assertEqual(instruction_candidates(rows), [])

    def test_preserve_exact_text_and_ignore_unrelated_assistant_duplicates(self):
        rows = [Message("a", "assistant", "claim")] * 2 + [Message("u", "user", " task ")]
        candidate, = instruction_candidates(rows)
        self.assertTrue(validate_citation(candidate, rows))
        self.assertFalse(validate_citation(dict(candidate, text="task"), rows))
