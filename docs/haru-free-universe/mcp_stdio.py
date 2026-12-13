"""Local stdio subset of MCP 2025-11-25; only fixed read-only catalog tools."""
import json
import sys
from catalog_tools import catalog_summary, catalog_review_batch, shortlist

VERSION = "2025-11-25"
MAX_LINE = 65536
EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}
TOOLS = [
    {"name": "haru_catalog_summary", "description": "Summarize the validated local discovery catalog.", "inputSchema": EMPTY},
    {"name": "haru_catalog_review_batch", "description": "Preview bounded review batches, without dispatch.", "inputSchema": {
        "type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 35},
        "batch_size": {"type": "integer", "minimum": 1, "maximum": 5}}, "additionalProperties": False}},
    {"name": "haru_mcp_shortlist", "description": "Return the fixed shortlist of discovery IDs.", "inputSchema": EMPTY},
]


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def error(ident, code, message):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


class Session:
    def __init__(self):
        self.state = "new"

    def handle(self, message):
        if type(message) is not dict or message.get("jsonrpc") != "2.0":
            return error(None, -32600, "Invalid Request")
        method = message.get("method")
        ident = message.get("id")
        if type(method) is not str:
            return error(None, -32600, "Invalid Request")
        if "id" not in message:
            if method == "notifications/initialized" and self.state == "negotiated":
                self.state = "ready"
            return None
        if type(ident) not in (int, str):
            return error(None, -32600, "Invalid Request")
        params = message.get("params", {})
        if type(params) is not dict:
            return error(ident, -32602, "Invalid params")
        if method == "initialize":
            if self.state != "new" or type(params.get("protocolVersion")) is not str:
                return error(ident, -32602, "Invalid initialization")
            self.state = "negotiated"
            result = {"protocolVersion": VERSION, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "haru-local-catalog", "version": "0.1.0"}}
        elif method == "ping":
            result = {}
        elif self.state != "ready":
            return error(ident, -32000, "Session not initialized")
        elif method == "tools/list":
            if params.get("cursor") is not None:
                return error(ident, -32602, "Invalid cursor")
            result = {"tools": TOOLS}
        elif method == "tools/call":
            args = params.get("arguments", {})
            name = params.get("name")
            if type(args) is not dict or type(name) is not str:
                return error(ident, -32602, "Invalid params")
            try:
                if name == "haru_catalog_summary" and not args:
                    output = catalog_summary()
                elif name == "haru_mcp_shortlist" and not args:
                    output = shortlist()
                elif name == "haru_catalog_review_batch" and set(args) <= {"limit", "batch_size"}:
                    limit, size = args.get("limit", 35), args.get("batch_size", 5)
                    if type(limit) is not int or not 1 <= limit <= 35 or type(size) is not int or not 1 <= size <= 5:
                        return error(ident, -32602, "Invalid review bounds")
                    output = catalog_review_batch(limit, size)
                else:
                    return error(ident, -32602, "Unknown tool or invalid arguments")
            except (ValueError, OSError, KeyError, TypeError):
                return error(ident, -32603, "Local catalog validation failed")
            result = {"content": [{"type": "text", "text": json.dumps(output, ensure_ascii=True)}],
                      "structuredContent": output, "isError": False}
        else:
            return error(ident, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(source, sink):
    session = Session()
    while True:
        line = source.readline(MAX_LINE + 1)
        if not line:
            break
        if len(line) > MAX_LINE:
            sink.write((json.dumps(error(None, -32600, "Message too large")) + "\n").encode())
            sink.flush()
            break
        try:
            data = json.loads(line, object_pairs_hook=unique,
                              parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid constant")))
            reply = session.handle(data)
        except (ValueError, UnicodeError, RecursionError):
            reply = error(None, -32700, "Parse error")
        if reply is not None:
            sink.write((json.dumps(reply, ensure_ascii=True) + "\n").encode())
            sink.flush()


if __name__ == "__main__":
    serve(sys.stdin.buffer, sys.stdout.buffer)
