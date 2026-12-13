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
