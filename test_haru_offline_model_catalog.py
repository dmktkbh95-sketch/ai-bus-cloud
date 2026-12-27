import json
import pathlib
import subprocess
import sys
import unittest
sys.path.insert(0, str(pathlib.Path(__file__).parent / "personal-agent/server"))
from offline_model_catalog import normalize, read_catalog, MAX_BYTES, MAX_ROWS


class OfflineCatalogTests(unittest.TestCase):
    def test_openai_compatible_providers(self):
        for provider in ("claude", "groq", "nvidia", "openrouter"):
            with self.subTest(provider=provider):
                result = normalize(provider, {"data": [{"id": "z:free", "pricing": {"prompt": "0"}}, {"id": "a"}, {"id": "a"}]})
                self.assertEqual(result["models"], ["a", "z:free"])
                self.assertEqual(result["row_count"], 3)
                self.assertFalse(result["free_verified"])
                self.assertFalse(result["execution_authorized"])
                self.assertFalse(result["auth_verified"])
                self.assertFalse(result["generation_verified"])
                self.assertEqual(result["inference_calls"], 0)

    def test_gemini_and_pagination(self):
        result = normalize("gemini", {"models": [
            {"name": "models/gemini-test", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/embed-test", "supportedGenerationMethods": ["embedContent"]}],
            "nextPageToken": "token-that-must-not-be-output"})
        self.assertEqual(result["models"], ["gemini-test"])
        self.assertEqual(result["skipped_non_generation"], 1)
        self.assertTrue(result["pagination_pending"])
        self.assertNotIn("token-that-must-not-be-output", repr(result))

    def test_malformed_data_fails_closed(self):
        for payload in ({}, {"data": "bad"}, {"data": [None]}, {"data": [{"id": "spaces bad"}]},
                        {"data": [{"id": "a"}], "has_more": "false"},
                        {"data": [{"id": "a"}], "nextPageToken": []},
                        {"data": [{"id": "a"}] * (MAX_ROWS + 1)}):
            with self.subTest(payload_type=type(payload)):
                with self.assertRaises(ValueError):
                    normalize("groq", payload)

    def test_bad_json_and_bounds(self):
        for raw in (b"", b"\xff", b"{}", b'{"data":[],"data":[]}', b'{"data":[],"x":NaN}', b"x"*(MAX_BYTES+1)):
            with self.assertRaises(ValueError):
                read_catalog("groq", raw)

    def test_cli_real_stdin(self):
        path = pathlib.Path(__file__).parent/"personal-agent/server/offline_model_catalog.py"
        result = subprocess.run([sys.executable, str(path), "--provider", "openrouter"], input=b'{"data":[{"id":"fixture/model:free","secret":"do-not-output"}]}', capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["models"], ["fixture/model:free"])
        self.assertNotIn(b"do-not-output", result.stdout)
        invalid = subprocess.run([sys.executable,str(path),"--provider","groq"],input=b'{"data":[{"id":"invalid id"}]}',capture_output=True)
        self.assertEqual(invalid.returncode,2)
        self.assertEqual(invalid.stdout,b"")
        self.assertEqual(invalid.stderr,b"invalid_catalog\n")
