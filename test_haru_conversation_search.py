"""Run owner-scoped search UI and privacy checks in the existing offline CI."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent
TESTS = ROOT / "personal-agent" / "tests"

class ConversationSearchOfflineTests(unittest.TestCase):
    def test_search_client(self):
        result = subprocess.run(
            ["node", "--test", "--test-reporter=tap", str(TESTS / "test_conversation_search_client.mjs")],
            cwd=ROOT, capture_output=True, text=True, timeout=45,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("# pass 5", result.stdout)

    def test_search_privacy_and_owner_scope(self):
        for name in ("test_conversation_search_logging.py", "test_conversation_source_search.py"):
            with self.subTest(name=name):
                result = subprocess.run(
                    [sys.executable, str(TESTS / name)],
                    cwd=ROOT, capture_output=True, text=True, timeout=45,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

