"""Offline checks for the static dashboard entry points."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


DASHBOARD = Path(__file__).resolve().parent / "dashboard"


class DashboardBuildTest(unittest.TestCase):
    def run_build(self, dashboard, *args):
        return subprocess.run(
            [sys.executable, str(dashboard / "build.py"), *args],
            capture_output=True, text=True, check=False,
        )

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_committed_html_matches_inputs(self):
        self.assert_success(self.run_build(DASHBOARD, "--check"))

    def test_check_reports_stale_and_missing_without_writing(self):
        with tempfile.TemporaryDirectory() as location:
            dashboard = Path(location) / "dashboard"
            dashboard.mkdir()
            for name in ("build.py", "snapshot.json", "discussions.json", "template.html"):
                shutil.copyfile(DASHBOARD / name, dashboard / name)

            self.assert_success(self.run_build(dashboard))
            index, chat = dashboard / "index.html", dashboard / "chat.html"
            expected = index.read_bytes()
            self.assertEqual(chat.read_bytes(), expected)

            index.write_bytes(b"stale artifact")
            chat.unlink()
            result = self.run_build(dashboard, "--check")
            self.assertEqual(result.returncode, 1)
            self.assertIn("index.html, chat.html", result.stderr)
            self.assertEqual(index.read_bytes(), b"stale artifact")
            self.assertFalse(chat.exists())

            self.assert_success(self.run_build(dashboard))
            self.assertEqual(index.read_bytes(), expected)
            self.assertEqual(chat.read_bytes(), expected)
            self.assert_success(self.run_build(dashboard, "--check"))
