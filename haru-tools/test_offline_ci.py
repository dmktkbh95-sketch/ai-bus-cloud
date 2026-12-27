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
        self.assertTrue(set(offline_ci.SUITES['team']) <= set(full))
        self.assertIn('test_ai_team_dispatch_efficiency.py',full)
        self.assertEqual(len(set(full)), len(full))
        self.assertIn("test_jobs_write_transactions.py", full)
        self.assertTrue(set(offline_ci.SUITES["fast"]) < set(offline_ci.SUITES["full"]))

    def test_full_gate_executes_source_and_style(self):
        name = "test_ux_source_and_style.py"
        self.assertEqual(offline_ci.SUITES["full"].count(name), 1)
        result = offline_ci.run_one(name)
        self.assertEqual(result.code, 0, result.output)
        self.assertGreaterEqual(result.ran - result.skipped - result.expected_failures, 3)

    def test_full_gate_executes_queue_hardening(self):
        name = "test_haru_queue_hardening.py"
        self.assertIn(name, offline_ci.SUITES["full"])
        result = offline_ci.run_one(name)
        self.assertEqual(result.code, 0, result.output)
        self.assertGreater(result.ran - result.skipped - result.expected_failures, 0)

    def test_full_gate_collects_exact_condition_denominator(self):
        name='test_condition_challenge.py'
        self.assertEqual(offline_ci.SUITES['full'].count(name),1)
        result=offline_ci.run_one(name)
        self.assertEqual(result.code,0,result.output)
        self.assertEqual((result.ran,result.skipped,result.expected_failures),(7,0,0))

    def test_condition_gate_rejects_missing_or_skipped_tests(self):
        for summary in ('Ran 6 tests in 0.01s\n\nOK\n','Ran 7 tests in 0.01s\n\nOK (skipped=1)\n','Ran 8 tests in 0.01s\n\nOK\n'):
            with patch.object(offline_ci.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'',summary)):
                self.assertEqual(offline_ci.run_one('test_condition_challenge.py').code,65)

    def test_full_gate_collects_read_only_connector_regressions(self):
        for name,count in (('test_drive_ack_observer.py',4),('test_gmail_history_cursor.py',6),('test_gmail_history_poller.py',11),('test_mac_remote_oss.py',8),('test_local_device_enrollment.py',6),('test_local_pairing_host.py',7),('test_remote_action_grant.py',7),('test_local_focus_dispatch.py',8),('test_handoff_evidence.py',7),('test_exact_local_focus_host.py',9),('test_local_remote_capability_status.py',10),('test_local_monitor_writer.py',8)):
            self.assertEqual(offline_ci.SUITES['full'].count(name),1)
            result=offline_ci.run_one(name)
            self.assertEqual(result.code,0,result.output)
            self.assertEqual(result.ran,count)

    def test_every_module_runs_and_failure_is_not_hidden(self):
        def fake(argv, **kwargs):
            self.assertEqual(argv[:2], [sys.executable, "-m"])
            self.assertTrue(kwargs["capture_output"])
            self.assertEqual(kwargs["timeout"], 90)
            return subprocess.CompletedProcess(argv, 1 if "test_x.py" in argv else 0,
                                               stdout="test output", stderr="Ran 1 test in 0.01s\n\nOK\n")
        with patch.object(offline_ci.subprocess, "run", side_effect=fake) as run:
            out = offline_ci.execute(("test_x.py", "test_y.py", "test_z.py"), 2)
        self.assertEqual(run.call_count, 3)
        self.assertEqual([r.name for r in out], ["test_x.py", "test_y.py", "test_z.py"])
        self.assertEqual([r.code for r in out], [1, 0, 0])

    def test_timeout_reports_failure_and_keeps_other_results(self):
        with patch.object(offline_ci.subprocess, "run", side_effect=[
            subprocess.TimeoutExpired("test", 90),
            subprocess.CompletedProcess([], 0, stdout="", stderr="Ran 1 test in 0.01s\n\nOK\n"),
        ]):
            out = offline_ci.execute(("test_x.py", "test_y.py"), 1)
        self.assertEqual([r.code for r in out], [124, 0])
        self.assertIn("timed out", out[0].output)

    def test_invalid_parallelism_is_rejected(self):
        for n in [True, 0, 3]:
            with self.assertRaises(ValueError):
                offline_ci.execute(("test_x.py",), n)

    def test_count_summary_and_skipped(self):
        self.assertEqual(offline_ci.counts("Ran 4 tests in 0.01s\n\nOK (skipped=1, expected failures=1)\n"),(4,1,1))
        self.assertIsNone(offline_ci.counts("fake output"))
        self.assertIsNone(offline_ci.counts("Ran 1 test in 0.01s\n\nOK (skipped=2)\n"))

    def test_zero_or_all_skipped_cannot_pass(self):
        for summary in ("", "Ran 0 tests in 0.000s\n\nOK\n",
                        "Ran 1 test in 0.001s\n\nOK (skipped=1)\n",
                        "Ran 1 test in 0.001s\n\nOK (expected failures=1)\n"):
            with patch.object(offline_ci.subprocess,"run",return_value=subprocess.CompletedProcess([],0,"",summary)):
                self.assertEqual(offline_ci.run_one("test_fixture.py").code,65)

    def test_measured_report_contains_no_raw_output(self):
        fixture=offline_ci.Result("test_a.py",0,1,"private fixture log",3,1,0)
        with patch.object(offline_ci,"execute",return_value=(fixture,)):
            _,report=offline_ci.measured_run(("test_a.py",),1)
        self.assertEqual(report["modules"][0]["ran"],3)
        self.assertNotIn("private fixture log",str(report))

    def test_benchmark_refuses_mismatched_coverage_or_failure(self):
        first={"seconds":4,"modules":[{"name":"a","exit_code":0,"ran":3,"skipped":0,"expected_failures":0}]}
        second={"seconds":2,"modules":[dict(first["modules"][0])]}
        self.assertEqual(offline_ci.compare_runs(first,second),{"comparable":True,"speedup":2.0})
        second["modules"][0]["ran"]=2
        self.assertFalse(offline_ci.compare_runs(first,second)["comparable"])
        second["modules"][0]["ran"]=3
        second["modules"][0]["exit_code"]=1
        self.assertIsNone(offline_ci.compare_runs(first,second)["speedup"])


if __name__ == "__main__":
    unittest.main()
