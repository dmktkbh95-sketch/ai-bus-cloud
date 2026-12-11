import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import offline_ci


class OfflineCITests(unittest.TestCase):
    def test_original_coverage_and_fast_subset(self):
        full = offline_ci.SUITES["full"]
        self.assertEqual(len(full), 14)
        self.assertEqual(len(set(full)), len(full))
        self.assertIn("test_jobs_write_transactions.py", full)
        self.assertTrue(set(offline_ci.SUITES["fast"]) < set(offline_ci.SUITES["full"]))

    def test_every_module_runs_and_failure_is_not_hidden(self):
        def fake(argv, **kwargs):
            self.assertEqual(argv[:2], [sys.executable, "-m"])
            self.assertTrue(kwargs["capture_output"])
            self.assertEqual(kwargs["timeout"], 90)
            return subprocess.CompletedProcess(argv, 1 if "test_x.py" in argv else 0,
                                               stdout="test output", stderr="")
        with patch.object(offline_ci.subprocess, "run", side_effect=fake) as run:
            out = offline_ci.execute(("test_x.py", "test_y.py", "test_z.py"), 2)
        self.assertEqual(run.call_count, 3)
        self.assertEqual([r.name for r in out], ["test_x.py", "test_y.py", "test_z.py"])
        self.assertEqual([r.code for r in out], [1, 0, 0])

    def test_timeout_reports_failure_and_keeps_other_results(self):
        with patch.object(offline_ci.subprocess, "run", side_effect=[
            subprocess.TimeoutExpired("test", 90),
            subprocess.CompletedProcess([], 0, stdout="", stderr=""),
        ]):
            out = offline_ci.execute(("test_x.py", "test_y.py"), 1)
        self.assertEqual([r.code for r in out], [124, 0])
        self.assertIn("timed out", out[0].output)

    def test_invalid_parallelism_is_rejected(self):
        for n in [True, 0, 3]:
            with self.assertRaises(ValueError):
                offline_ci.execute(("test_x.py",), n)


if __name__ == "__main__":
    unittest.main()
