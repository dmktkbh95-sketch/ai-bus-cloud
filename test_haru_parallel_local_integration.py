"""Bounded Mac integration test scheduling, no model or host sandbox execution."""
import sys
import threading
import unittest
import subprocess
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
import haru_mac_development as mac


class ParallelIntegrationRegressionTests(unittest.TestCase):
    def test_serial_and_parallel_run_every_distinct_pattern(self):
        patterns = ["test_b.py", "test_a.py", "test_a.py"]
        for workers in (1, 2):
            with patch.object(mac.macos_dev_sandbox, "run_tests") as run:
                result = mac.run_integration_regressions(Path("fixture"), patterns, workers=workers)
            self.assertCountEqual([c.args[2] for c in run.call_args_list], ["test_a.py", "test_b.py"])
            self.assertEqual(result["test_patterns_passed"], 2)
            self.assertEqual(result["test_workers"], workers)

    def test_parallel_execution_is_real_and_bounded(self):
        barrier = threading.Barrier(2, timeout=10)
        lock = threading.Lock()
        active = peak = 0
        def run(*args):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                barrier.wait()
            finally:
                with lock:
                    active -= 1
        with patch.object(mac.macos_dev_sandbox, "run_tests", side_effect=run):
            result = mac.run_integration_regressions(Path("fixture"),
                ["test_a.py", "test_b.py", "test_c.py", "test_d.py"], workers=2)
        self.assertEqual(peak, 2)
        self.assertEqual(active, 0)
        self.assertEqual(result["test_patterns_passed"], 4)

    def test_failed_parallel_test_propagates_after_other_workers_finish(self):
        barrier = threading.Barrier(2, timeout=10)
        finished = threading.Event()
        def run(_, __, pattern):
            barrier.wait()
            if pattern == "test_a.py":
                raise subprocess.CalledProcessError(1, "fixture")
            finished.set()
        with patch.object(mac.macos_dev_sandbox, "run_tests", side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError):
                mac.run_integration_regressions(Path("fixture"), ["test_a.py", "test_b.py"], workers=2)
        self.assertTrue(finished.is_set())

    def test_invalid_patterns_and_capacity_fail_before_sandbox(self):
        with patch.object(mac.macos_dev_sandbox, "run_tests") as run:
            for patterns, workers in (([], 1), (["../test_a.py"], 2), (["test_a.py"], 3)):
                with self.subTest(patterns=patterns, workers=workers), self.assertRaises(ValueError):
                    mac.run_integration_regressions(Path("fixture"), patterns, workers=workers)
            run.assert_not_called()

if __name__ == "__main__":
    unittest.main()
