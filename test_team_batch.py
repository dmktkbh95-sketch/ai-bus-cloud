import tempfile
import unittest
from pathlib import Path
from team_batch import run,release_priority,read,content_check,opportunity_audit
class TeamBatchTests(unittest.TestCase):
    def test_batch_and_idempotence(self):
        with tempfile.TemporaryDirectory() as d:
            first=run(d);second=run(d)
            self.assertEqual(first["new_verified"],3)
            self.assertEqual(first["failed"],0)
            self.assertEqual(second["new_verified"],0)
            self.assertEqual(second["reused"],3)
    def test_limits(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): run(d,4)
    def test_dependencies(self):
        b=read("RELEASE_BACKLOG.json");x=release_priority(b)
        self.assertNotIn("REL-04",[i["id"] for i in x["ranking"]])
        self.assertIn("REL-04",[i["id"] for i in x["blocked"]])
    def test_content(self):
        self.assertEqual(content_check({})["margin_scenarios"][1]["decision"],"TIE")
    def test_duplicates(self):
        x=opportunity_audit({"items":read("OPPORTUNITIES.json")["items"],"existing":["RECOVERY-001","REV-003","UX-003","CAR-01"]})
        self.assertEqual(len(x["duplicate_or_existing"]),4)
        self.assertEqual(x["ranking"],[])
