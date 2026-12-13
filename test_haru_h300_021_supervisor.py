"""Offline H300-021 supervisor boundary tests; no network or provider calls."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from haru_autonomous_cycle_supervisor import AutonomousCycleSupervisor, SupervisorBlocked


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # macOS can report /var or /tmp aliases for the test sandbox.
        self.path = Path(self.tmp.name).resolve() / "supervisor.sqlite"

    def make(self, **kwargs):
        return AutonomousCycleSupervisor(self.path, **kwargs)

    def test_safe_failures_open_and_survive_restart(self):
        s = self.make(max_consecutive_failures=2)
        self.assertFalse(s.run_cycle(lambda: {"state": "safe_retry"})["circuit_open"])
        self.assertTrue(s.run_cycle(lambda: {"state": "safe_retry"})["circuit_open"])
        self.assertEqual(self.make(max_consecutive_failures=2).run_cycle(
            lambda: self.fail("unexpected dispatch"))["state"], "circuit_open")

    def test_idle_does_not_clear_failure(self):
        s = self.make()
        s.run_cycle(lambda: {"state": "safe_retry"})
        self.assertEqual(s.run_cycle(lambda: {"state": "idle"})["consecutive_failures"], 1)
        self.assertEqual(s.run_cycle(lambda: {"state": "awaiting_review"})["consecutive_failures"], 0)

    def test_exception_and_unknown_outcome_fail_closed(self):
        s = self.make()
        def fail():
            raise RuntimeError("private error details")
        result = s.run_cycle(fail)
        self.assertTrue(result["circuit_open"])
        self.assertNotIn("private error", str(result))
        self.assertEqual(result["state"], "worker_error")

    def test_unknown_outcome_opens_immediately(self):
        self.assertTrue(self.make().run_cycle(lambda: {"state": "unexpected"})["circuit_open"])

    def test_interrupted_cycle_fences_restart(self):
        s = self.make()
        def interrupted():
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            s.run_cycle(interrupted)
        self.assertEqual(self.make().run_cycle(lambda: self.fail("replayed"))["state"],
                         "inflight_fenced")

    def test_second_supervisor_cannot_dispatch_concurrently(self):
        s = self.make()
        other = self.make()
        def outer():
            self.assertEqual(other.run_cycle(lambda: self.fail("double dispatch"))["state"],
                             "inflight_fenced")
            return {"state": "awaiting_review"}
        self.assertEqual(s.run_cycle(outer)["state"], "awaiting_review")

    def test_policy_mismatch_rejected(self):
        self.make(max_consecutive_failures=2)
        with self.assertRaises(SupervisorBlocked):
            self.make(max_consecutive_failures=3)

    def test_symlink_parent_is_rejected(self):
        real_directory = self.path.parent / "real"
        real_directory.mkdir()
        alias = self.path.parent / "alias"
        alias.symlink_to(real_directory, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "unsafe_supervisor_path"):
            AutonomousCycleSupervisor(alias / "supervisor.sqlite")
        self.assertFalse((real_directory / "supervisor.sqlite").exists())

    def test_invalid_path_rejected(self):
        with self.assertRaises(ValueError):
            AutonomousCycleSupervisor(":memory:")


if __name__ == "__main__":
    unittest.main()
