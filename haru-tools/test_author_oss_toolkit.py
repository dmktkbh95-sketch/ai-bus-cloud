"""Offline regression of author acceleration helpers; no inference or installs."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "personal-agent/server"), str(ROOT / "haru-tools")]
import author_source_index as index
import local_author_benchmark as bench


class Response:
    status = 200
    def read(self, _limit):
        return json.dumps({"done": True, "model": "local-fixture",
                           "message": {"content": "7"},
                           "prompt_eval_count": 12, "eval_count": 1,
                           "load_duration": 10, "eval_duration": 20}).encode()


class Connection:
    instances = []
    def __init__(self, host, port, timeout):
        self.endpoint = (host, port, timeout)
        self.closed = False
        self.instances.append(self)
    def request(self, method, path, body, headers):
        self.sent = (method, path, json.loads(body), headers)
    def getresponse(self):
        return Response()
    def close(self):
        self.closed = True


class AuthorOSSTests(unittest.TestCase):
    def test_source_scope_and_bounds(self):
        for src in ({"../escape.py": "x=1"}, {"/tmp/test.py": "x=1"},
                    {"x.py": "x" * 100001}, {"x.js": "x"}):
            with self.assertRaises(ValueError):
                index.approved_python(src)
        with patch.object(index, "symbol_spans", return_value=[{"first": 1, "last": 2}]), patch.object(
                index, "structure_matches", return_value=1):
            self.assertEqual(index.source_index({"ok.py": "def f(): pass", "new.py": None}),
                             {"ok.py": {"symbols": [{"first": 1, "last": 2}], "function_count": 1}})

    def test_synthetic_benchmark_is_opt_in_and_loopback_only(self):
        with self.assertRaises(ValueError):
            bench.benchmark("ollama", "local-fixture", connection=Connection)
        with self.assertRaises(ValueError):
            bench.benchmark("https://external.example", "local-fixture",
                            isolated=True, connection=Connection)
        result = bench.benchmark("ollama", "local-fixture", isolated=True, connection=Connection)
        c = Connection.instances[-1]
        self.assertEqual(c.endpoint[:2], ("127.0.0.1", 11434))
        self.assertEqual(c.sent[2]["messages"], bench.MESSAGES)
        self.assertTrue(c.closed)
        self.assertTrue(result["fixture_passed"])
        self.assertFalse(result["production_enabled"])
        self.assertEqual(result["metrics"]["output_tokens"], 1)

    def test_unexpected_backend_response_rejected(self):
        class Redirect(Connection):
            def getresponse(self):
                r = Response()
                r.status = 302
                return r
        with self.assertRaises(RuntimeError):
            bench.benchmark("litellm", "local-fixture", isolated=True, connection=Redirect)
        self.assertTrue(Connection.instances[-1].closed)


if __name__ == "__main__":
    unittest.main()
