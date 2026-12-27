import sys
from pathlib import Path
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import factory_oss

class P0CoverageTests(unittest.TestCase):
    def test_coverage_wraps_only_queue_and_writes_to_temp_directory(self):
        with mock.patch.object(factory_oss, "run", return_value={"exit_code": 0}) as run:
            result = factory_oss.run_queue_coverage()
        self.assertEqual(result["exit_code"], 0)
        first, report = run.call_args_list
        name, argv = first.args
        self.assertEqual(report.args[0], "coverage-report")
        self.assertEqual(name, "coverage-serial")
        self.assertEqual(argv[:5], [sys.executable, "-m", "coverage", "run", "--branch"])
        self.assertEqual(argv[-3:], ["-m", "pytest", factory_oss.TEST])
        self.assertTrue(argv[6].startswith("personal-agent/server"))
        data = Path(argv[8])
        self.assertEqual(data.name, ".coverage")
        self.assertFalse(data.parent.exists())

    def test_linter_only_uses_the_fixed_factory_paths(self):
        with mock.patch.object(factory_oss, "run", return_value={"exit_code": 0}) as run:
            factory_oss.run_ruff(Path(sys.executable).parent)
        argv = run.call_args.args[1]
        self.assertEqual(argv[1:], ["check", "--select", "E9,F63,F7,F82", "haru-tools", "personal-agent/server"])
