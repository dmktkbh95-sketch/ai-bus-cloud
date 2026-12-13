"""Fixed local client for HARU catalog MCP. No external endpoints or user data."""
import json
import os
from pathlib import Path
import subprocess
import sys

VERSION = "2025-11-25"
SERVER = Path(__file__).resolve().with_name("mcp_stdio.py")
EXPECTED = {"haru_catalog_summary", "haru_catalog_review_batch", "haru_mcp_shortlist"}


def _request(ident, method, params=None):
    return {"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}}


def run_catalog_checks():
    messages = [
        _request(1, "initialize", {"protocolVersion": VERSION, "capabilities": {},
                                   "clientInfo": {"name": "haru-local-client", "version": "0.1.0"}}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        _request(2, "tools/list"),
        _request(3, "tools/call", {"name": "haru_catalog_summary"}),
        _request(4, "tools/call", {"name": "haru_catalog_review_batch", "arguments": {"limit": 5, "batch_size": 5}}),
        _request(5, "tools/call", {"name": "haru_mcp_shortlist"}),
    ]
    # Fixed executable and trusted checkout path only. Do not inherit provider credentials.
    result = subprocess.run([sys.executable, "-E", "-s", str(SERVER)],
                            input="".join(json.dumps(x) + "\n" for x in messages),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            cwd=SERVER.parent, env={"PATH": os.defpath}, timeout=15, check=True)
    if len(result.stdout) > 65536 or result.stderr:
        raise ValueError("unexpected process output")
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    if len(replies) != 5 or [r.get("id") for r in replies] != [1, 2, 3, 4, 5]:
        raise ValueError("unexpected reply IDs")
    if any(r.get("jsonrpc") != "2.0" or "error" in r or "result" not in r for r in replies):
        raise ValueError("invalid reply")
    if replies[0]["result"].get("protocolVersion") != VERSION:
        raise ValueError("unexpected protocol")
    tools = replies[1]["result"]["tools"]
    if len(tools) != len(EXPECTED) or {x["name"] for x in tools} != EXPECTED:
        raise ValueError("unexpected tool roster")
    outputs = []
    for r in replies[2:]:
        item = r["result"]
        data = item["structuredContent"]
        if item.get("isError") is not False or data.get("execution_authorized") is not False:
            raise ValueError("unexpected authorization or error")
        if len(item["content"]) != 1 or json.loads(item["content"][0]["text"]) != data:
            raise ValueError("inconsistent tool response")
        outputs.append(data)
    summary, batch, shortlist = outputs
    if summary.get("catalog_total") != 5200 or summary.get("mcp_candidates") != 788:
        raise ValueError("catalog drift")
    if len(batch["batches"]) != 1 or len(batch["batches"][0]) != 5 or shortlist.get("count") != 4:
        raise ValueError("review output drift")
    return {"local_mcp_tools_verified": len(outputs), "catalog": summary,
            "review_preview": batch, "shortlist": shortlist,
            "external_resources_connected": 0, "execution_authorized": False}


if __name__ == "__main__":
    print(json.dumps(run_catalog_checks(), indent=2))
