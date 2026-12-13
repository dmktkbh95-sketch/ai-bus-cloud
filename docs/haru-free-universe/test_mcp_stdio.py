import io
import json
from pathlib import Path
import subprocess
import sys
import unittest

from catalog_tools import catalog_summary, catalog_review_batch, shortlist
from mcp_stdio import Session, VERSION, MAX_LINE, serve


def request(method, params=None, ident=1):
    return {"jsonrpc": "2.0", "method": method, "id": ident, "params": params or {}}


def initialized():
    s = Session()
    s.handle(request("initialize", {"protocolVersion": VERSION}))
    s.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return s


class CatalogToolsTest(unittest.TestCase):
    def test_actual_catalog(self):
        result = catalog_summary()
        self.assertEqual(result["catalog_total"], 5200)
        self.assertEqual(result["mcp_candidates"], 788)
        self.assertFalse(result["execution_authorized"])

    def test_actual_batch(self):
        result = catalog_review_batch(7, 3)
        self.assertEqual(sum(map(len, result["batches"])), 7)
        self.assertFalse(result["execution_authorized"])

    def test_shortlist_bound_to_catalog(self):
        result = shortlist()
        self.assertEqual(result["count"], 4)
        self.assertFalse(result["execution_authorized"])

    def test_requires_handshake(self):
        s = Session()
        self.assertEqual(s.handle(request("tools/list"))["error"]["code"], -32000)
        self.assertEqual(s.handle(request("initialize", {"protocolVersion": VERSION}))["result"]["protocolVersion"], VERSION)
        self.assertEqual(s.handle(request("tools/list"))["error"]["code"], -32000)
        self.assertIsNone(s.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(len(s.handle(request("tools/list"))["result"]["tools"]), 3)

    def test_tool_call(self):
        result = initialized().handle(request("tools/call", {"name": "haru_catalog_summary"}))["result"]
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        self.assertFalse(result["structuredContent"]["execution_authorized"])

    def test_denies_unknown_and_invalid_args(self):
        s = initialized()
        for args in ({"name": "shell"}, {"name": "haru_catalog_summary", "arguments": {"path": "/tmp"}},
                     {"name": "haru_catalog_review_batch", "arguments": {"limit": 36}},
                     {"name": "haru_catalog_review_batch", "arguments": {"batch_size": True}}):
            self.assertEqual(s.handle(request("tools/call", args))["error"]["code"], -32602)

    def test_bad_id_and_duplicate_json(self):
        self.assertEqual(initialized().handle(request("ping", ident=True))["error"]["code"], -32600)
        out = io.BytesIO()
        serve(io.BytesIO(b'{"jsonrpc":"2.0","id":1,"id":2,"method":"ping"}\n'), out)
        self.assertEqual(json.loads(out.getvalue())["error"]["code"], -32700)

    def test_bounded_input(self):
        out = io.BytesIO()
        serve(io.BytesIO(b"x" * (MAX_LINE + 1) + b"\n"), out)
        self.assertEqual(json.loads(out.getvalue())["error"]["code"], -32600)

    def test_stdio_subprocess(self):
        messages = [request("initialize", {"protocolVersion": VERSION}, 1),
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    request("tools/list", ident=2),
                    request("tools/call", {"name": "haru_catalog_review_batch",
                                            "arguments": {"limit": 5, "batch_size": 5}}, 3)]
        result = subprocess.run([sys.executable, str(Path(__file__).with_name("mcp_stdio.py"))],
                                input="".join(json.dumps(m) + "\n" for m in messages),
                                capture_output=True, text=True, timeout=10, check=True)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3])
        self.assertEqual(len(replies[2]["result"]["structuredContent"]["batches"][0]), 5)
        self.assertFalse(replies[2]["result"]["structuredContent"]["execution_authorized"])


if __name__ == "__main__":
    unittest.main()
