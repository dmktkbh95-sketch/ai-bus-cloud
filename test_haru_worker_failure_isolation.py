"""Regression tests for the existing continuous author loop, no model/network calls."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from autonomous_code_loop import run_forever


class Stop:
    def __init__(self, limit=1):
        self.waits = []
        self.limit = limit

    def is_set(self):
        return len(self.waits) >= self.limit

    def wait(self, delay):
        self.waits.append(delay)


class WorkerFailureIsolationTests(unittest.TestCase):
    def run_fixture(self, factory, stop):
        tasks = [{"id": "fixture"}]
        with patch("autonomous_code_loop._approved_tasks", return_value=tasks) as approvals, \
             patch("autonomous_code_loop._admit_tasks") as admit:
            run_forever(object(), "catalog", "approvals", factory, stop=stop)
        self.assertEqual(approvals.call_count, stop.limit)
        self.assertEqual(admit.call_count, stop.limit)

    def test_failed_worker_does_not_stop_healthy_worker_or_next_cycle(self):
        calls = []
        class Runner:
            def run_once(self, worker, **kw):
                calls.append((worker, kw))
                if worker == "code-worker-1":
                    raise RuntimeError("private fixture")
                return {"state": "awaiting_review"}
        stop = Stop(2)
        with self.assertLogs("autonomous_code_loop", "WARNING") as logs:
            self.run_fixture(Runner, stop)
        self.assertEqual(len(calls), 4)
        self.assertEqual(sum(w == "code-worker-2" for w, _ in calls), 2)
        self.assertTrue(all(kw["require_review"] is True and kw["approved_tasks"] == [{"id": "fixture"}] for _, kw in calls))
        self.assertEqual(stop.waits, [5, 5])
        self.assertNotIn("private fixture", "\n".join(logs.output))

    def test_factory_failure_is_isolated(self):
        def broken_factory():
            raise OSError("fixture")
        stop = Stop()
        with self.assertLogs("autonomous_code_loop", "WARNING") as logs:
            self.run_fixture(broken_factory, stop)
        self.assertEqual(len(logs.output), 2)
        self.assertEqual(stop.waits, [5])

    def test_invalid_worker_output_is_not_progress(self):
        class Runner:
            def run_once(self, *args, **kwargs):
                return {"not_state": True}
        stop = Stop()
        with self.assertLogs("autonomous_code_loop", "WARNING"):
            self.run_fixture(Runner, stop)
        self.assertEqual(stop.waits, [5])

    def test_invalid_approval_still_fails_closed(self):
        with patch("autonomous_code_loop._approved_tasks", side_effect=ValueError("approval_catalog_mismatch")):
            with self.assertRaises(ValueError):
                run_forever(object(), "catalog", "approval",
                            lambda: self.fail("worker must not start"), stop=Stop())


if __name__ == "__main__":
    unittest.main()
