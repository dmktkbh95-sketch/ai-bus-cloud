import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from haru_local_model_probe import probe


class LocalModelProbeTests(unittest.TestCase):
    def assert_probe(self, installed, expected, authors, missing, reviewer):
        class LocalOpener:
            def open(self, url, timeout):
                if url != "http://127.0.0.1:11434/api/tags":
                    raise AssertionError(url)
                return io.BytesIO(json.dumps({"models": [{"model": name} for name in installed]}).encode())

        with patch("haru_dev_service.providers.local_opener", return_value=LocalOpener()):
            result = probe(("a", "b"), "r")
        self.assertEqual(result["status"], expected)
        self.assertEqual(result["available_authors"], authors)
        self.assertEqual(result["missing_authors"], missing)
        self.assertIs(result["reviewer_available"], reviewer)

    def test_no_configured_models_are_installed(self):
        self.assert_probe(["other"], "ollama_reviewer_missing", [], ["a", "b"], False)

    def test_one_author_and_a_separate_reviewer_are_enough(self):
        self.assert_probe(["b", "r", "other"], "ready", ["b"], ["a"], True)

    def test_missing_author_does_not_discard_evidence_of_reviewer(self):
        self.assert_probe(["r"], "ollama_author_missing", [], ["a", "b"], True)

    def test_unreachable_does_not_report_models_as_absent(self):
        with patch("haru_dev_service.providers.local_opener", side_effect=OSError):
            result = probe(("a", "b"), "r")
        self.assertEqual(result["status"], "ollama_unavailable")
        self.assertIsNone(result["missing_authors"])
        self.assertIsNone(result["reviewer_available"])

    def test_cli_detects_overlapping_roles_without_network_or_credentials(self):
        script = Path(__file__).resolve().parents[1] / "server" / "haru_local_model_probe.py"
        proc = subprocess.run([sys.executable, str(script), "--author-model", "same",
                               "--review-model", "same"], env={"PYTHONDONTWRITEBYTECODE": "1"},
                              text=True, capture_output=True, check=False, timeout=10)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("overlapping author/reviewer", proc.stderr)

    def test_same_model_cannot_be_author_and_reviewer(self):
        with patch("haru_dev_service.providers.local_opener") as opener:
            with self.assertRaises(ValueError):
                probe(("a", "r"), "r")
        opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
