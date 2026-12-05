import unittest
from unittest.mock import patch
from types import SimpleNamespace
import subprocess
from oss_inventory import catalog
from oss_extended_fixtures import FIXTURES
from oss_batch import coverage, run, child

class BatchContract(unittest.TestCase):
    def test_coverage(self):
        rows = coverage()
        self.assertEqual(len(rows), 100)
        self.assertEqual(sum(x["local_service_adapter"] for x in rows), 6)
        self.assertEqual(len(FIXTURES), 41)
        self.assertTrue(set(FIXTURES) <= {x["name"] for x in catalog()})
        self.assertTrue(all(x["verification"] == "not_run" and
                            not x["production_enabled"] for x in rows))
    def test_unregistered_never_launches(self):
        with patch("oss_batch.subprocess.run") as proc:
            self.assertEqual(run("unknown")["status"], "no_extended_fixture")
            proc.assert_not_called()
    def test_return_codes(self):
        for rc, status in [(0,"fixture_passed"), (3,"dependency_unavailable"),
                           (4,"fixture_error"), (5,"assertion_failed"),(-9,"process_failed")]:
            with patch("oss_batch.subprocess.run", return_value=SimpleNamespace(returncode=rc)) as proc:
                self.assertEqual(run("SymPy")["status"],status)
                self.assertNotIn("OPENAI_API_KEY", proc.call_args.kwargs["env"])
    def test_timeout(self):
        with patch("oss_batch.subprocess.run", side_effect=subprocess.TimeoutExpired("fixture",1)):
            self.assertEqual(run("SymPy",1)["status"],"timeout")
    def test_child(self):
        with patch.dict(FIXTURES, {"test_only": lambda: True}):
            self.assertEqual(child("test_only"),0)
        self.assertEqual(child("unknown"),2)
    def test_invalid_timeout(self):
        with self.assertRaises(ValueError):
            run("SymPy",0)

if __name__ == "__main__":
    unittest.main()
