"""Execute the imported chat-draft recovery regression in the existing offline gate."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent


class ChatDraftRecovery(unittest.TestCase):
    def test_mocked_chat_recovery(self):
        result = subprocess.run(
            ["node", str(ROOT / "personal-agent/tests/test_chat_draft_recovery.mjs")],
            cwd=ROOT, capture_output=True, text=True, timeout=45,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("A failed request can be manually retried", result.stdout)
        print(result.stdout.strip())
