import io
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import haru_dev_service as dev
import haru_mac_development as mac


class MacRosterTests(unittest.TestCase):
    def test_configured_pool_excludes_absent_models_and_preserves_order(self):
        roster = mac.MacModelRoster(("coder:7b", "alternate:3b", "not-installed"), "review:1b")
        runtime = Mock()
        runtime.inventory.return_value = {"alternate:3b", "coder:7b", "review:1b"}
        with patch.object(mac, "MacScheduler") as build:
            build.side_effect = lambda path, authors, reviewer, transport: Mock(
                author_models=authors, review_model=reviewer)
            _, inventory = mac.prepare_scheduler(Path("ignored.db"), roster, runtime)
        self.assertEqual(inventory["available_authors"], ["coder:7b", "alternate:3b"])
        self.assertEqual(inventory["missing_authors"], ["not-installed"])
        self.assertIs(build.call_args.kwargs["transport"], runtime.generate)

    def test_cloud_marking_and_same_role_are_rejected(self):
        cases = [(("gemini-3:cloud",), "review"), (("coder",), "coder"),
                 (("writer",), "qwen3-coder:480b-cloud"), (("coder", "coder"), "review")]
        for authors, review in cases:
            with self.subTest(authors=authors, review=review), self.assertRaises(ValueError):
                mac.MacModelRoster(authors, review)

    def test_daemon_remote_metadata_is_not_local_inventory(self):
        raw = (b'{"models":[{"model":"real:1b"},'
               b'{"model":"different-alias","remote_host":"https://ollama.com"},'
               b'{"model":"qwen3:cloud"},'
               b'{"model":"other-alias","remote_model":"external"}]}')
        opener = Mock()
        opener.open.return_value = io.BytesIO(raw)
        with patch.object(dev.providers, "local_opener", return_value=opener):
            self.assertEqual(dev.read_local_model_names(), {"real:1b"})


if __name__ == "__main__":
    unittest.main()
