import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "haru-tools"))
import factory_acceleration as f
import factory_oss as oss

class FactoryScaleTests(unittest.TestCase):
    def test_oss_preflight_stops_on_lint_failure(self):
        with patch.object(oss, "run_ruff", return_value={"exit_code": 1}), \
             patch.object(oss, "run") as run:
            self.assertEqual(oss.run_preflight(Path("/unused")), [{"exit_code": 1}])
            run.assert_not_called()

    def test_oss_preflight_runs_serial_queue_suite_after_lint(self):
        with patch.object(oss, "run_ruff", return_value={"exit_code": 0}), \
             patch.object(oss, "run", return_value={"exit_code": 0}) as run:
            self.assertEqual(len(oss.run_preflight(Path("/unused"))), 2)
            run.assert_called_once_with(
                "serial", [sys.executable, "-m", "pytest", oss.TEST]
            )

    def test_capacity_limits(self):
        # Explicit platform matrices avoid importing the host's policy into
        # a synthetic capacity fixture. Both platform limits stay asserted.
        for platform, cap, six_cpu_cap in (("linux", 20, 5), ("darwin", 4, 4)):
            with self.subTest(platform=platform), patch.object(f.sys, "platform", platform):
                self.assertEqual(f.capacity(20, 24, 40*f.GIB), cap)
                self.assertEqual(f.capacity(20, 6, 40*f.GIB), six_cpu_cap)
                self.assertEqual(f.capacity(20, 24, 4*f.GIB), 2)
                self.assertEqual(f.capacity(20, 24, f.GIB), 0)
                for invalid in (0, 21, True):
                    with self.assertRaises(ValueError):
                        f.capacity(invalid, 24, 40*f.GIB)

    def test_nested_cgroup_and_parent_limits(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            proc = root / "proc"
            proc.mkdir()
            mount = root / "cgroup"
            child = mount / "system.slice" / "runner"
            child.mkdir(parents=True)
            (proc / "cgroup").write_text("0::/system.slice/runner\n")
            (proc / "mountinfo").write_text(f"29 23 0:26 / {mount} rw - cgroup2 cgroup rw\n")
            for node, quota, maximum, current in (
                (child, "max 100000", "max", "0"),
                (child.parent, "200000 100000", str(4*f.GIB), str(f.GIB)),
            ):
                for name, value in (("cpu.max", quota), ("memory.max", maximum),
                                    ("memory.current", current), ("memory.high", "max")):
                    (node / name).write_text(value)
            self.assertEqual(f.linux_limits(24, 40*f.GIB, proc), (2, 3*f.GIB, True))
            # Route the observation to the same synthetic cgroup and meminfo
            # on any host. The real parser and capacity arithmetic still run;
            # no reliance on the host's /proc or memory pressure remains.
            (proc / "meminfo").write_text(f"MemAvailable: {40*f.GIB//1024} kB\n")
            real_path = f.Path
            real_limits = f.linux_limits
            def fixture_path(value, *args, **kwargs):
                if value == "/proc/self":
                    return proc
                if value == "/proc/meminfo":
                    return proc / "meminfo"
                return real_path(value, *args, **kwargs)
            with patch.object(f.sys, "platform", "linux"), \
                 patch.object(f, "Path", side_effect=fixture_path), \
                 patch.object(f, "linux_limits", side_effect=lambda cpus, available:
                              real_limits(cpus, available, proc)) as limits:
                self.assertEqual(f.capacity(20, cpus=24), 1)
                limits.assert_called_once_with(24, 40*f.GIB)
            (proc / "mountinfo").write_text(f"29 23 0:26 /hidden {mount} rw - cgroup2 cgroup rw\n")
            self.assertEqual(f.linux_limits(24, 40*f.GIB, proc), (1, 40*f.GIB, False))

    def test_full_coverage_and_failed_module(self):
        names = f.offline_ci.FULL
        with patch.object(f, "capacity", return_value=5), patch.object(
            f.offline_ci, "run_one", side_effect=lambda name:
                f.offline_ci.Result(name, int(name == names[0]), .01, "", 3)
        ):
            result = f.test_lane(8)
        self.assertEqual([x["name"] for x in result["modules"]], list(names))
        self.assertFalse(result["passed"])
        self.assertFalse(result["merge_authorized"])

    def test_partial_coverage_never_reports_full_pass(self):
        for skipped, expected in ((1, 0), (0, 1), (0, 0)):
            with self.subTest(skipped=skipped, expected=expected), patch.object(
                f, "capacity", return_value=20
            ), patch.object(f.offline_ci, "FULL", ("fixture.py",)), patch.object(
                f.offline_ci, "run_one", return_value=f.offline_ci.Result(
                    "fixture.py", 0, .01, "", 3, skipped, expected)
            ):
                result = f.test_lane(20)
                self.assertEqual(result["workers"], 1)
                self.assertEqual(result["capacity_slots"], 20)
                self.assertTrue(result["module_execution_passed"])
                self.assertEqual(result["coverage_complete"], not (skipped or expected))
                self.assertEqual(result["passed"], not (skipped or expected))
                self.assertFalse(result["merge_authorized"])

    def test_empty_suite_fails_closed(self):
        with patch.object(f, "capacity", return_value=20), patch.object(
            f.offline_ci, "FULL", ()
        ):
            with self.assertRaises(RuntimeError):
                f.test_lane(20)

    def test_speculative_batch_conflict_and_ancestry(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()
            git("init", "-q")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@localhost")
            def write(name, body):
                (root/name).write_text(body)
                git("add", name)
                git("commit", "-qm", name)
                return git("rev-parse", "HEAD")
            base = write("shared.txt", "base\n")
            left = write("shared.txt", "left\n")
            git("checkout", "--detach", base)
            right = write("new.txt", "right\n")
            git("checkout", "--detach", base)
            conflict = write("shared.txt", "conflict\n")
            before = git("rev-parse", "HEAD")
            result = f.batch(root, base, [left, right, conflict])
            self.assertEqual([r["state"] for r in result["items"]],
                             ["candidate_requires_full_ci", "candidate_requires_full_ci", "conflict"])
            self.assertEqual(git("rev-parse", "HEAD"), before)
            self.assertFalse(result["merge_authorized"])
            self.assertEqual(f.batch(root, left, [base])["items"][0]["state"], "ancestry_included")

if __name__ == "__main__":
    unittest.main()
