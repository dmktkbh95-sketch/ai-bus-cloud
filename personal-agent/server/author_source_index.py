"""Optional source indexing for already-approved author inputs only.

No repository traversal, no model dispatch, no automatic patch application.
DiskCache stores numeric metrics only, never prompts, source, or model output.
"""
import hashlib
import json
import os
from pathlib import Path
import stat

MAX_BYTES = 100000
MAX_NODES = 128
CACHE_LIMIT = 32 * 1024 * 1024

def approved_python(source):
    if not isinstance(source, dict) or not 1 <= len(source) <= 8:
        raise ValueError("invalid_source_scope")
    for path, body in source.items():
        if (not isinstance(path, str) or not path.endswith(".py")
                or path.startswith("/") or chr(92) in path
                or any(p in ("", ".", "..") for p in path.split("/"))):
            raise ValueError("invalid_source_path")
        if body is not None and (not isinstance(body, str) or len(body.encode()) > MAX_BYTES):
            raise ValueError("invalid_source_size")

def symbol_spans(body):
    import tree_sitter_python
    from tree_sitter import Language, Parser
    parser = Parser(Language(tree_sitter_python.language()))
    tree = parser.parse(body.encode("utf-8"))
    if tree.root_node.has_error:
        raise ValueError("source_parse_error")
    stack, spans = [tree.root_node], []
    while stack and len(spans) < MAX_NODES:
        node = stack.pop()
        if node.type in ("function_definition", "class_definition"):
            spans.append({"kind": node.type, "first": node.start_point[0] + 1,
                          "last": node.end_point[0] + 1})
        stack.extend(reversed(node.named_children))
    return spans

def structure_matches(body):
    from ast_grep_py import SgRoot
    root = SgRoot(body, "python").root()
    matches = root.find_all(kind="function_definition")
    return min(len(matches), MAX_NODES)

def source_index(source):
    approved_python(source)
    return {path: {"symbols": symbol_spans(body),
                   "function_count": structure_matches(body)}
            for path, body in source.items() if body is not None}

def cached_metrics(body, directory):
    """Private user-owned cache of numeric data, scoped to content/tool version."""
    from diskcache import Cache
    from importlib.metadata import version
    path = Path(directory).expanduser()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700
            or not hasattr(os, "getuid") or info.st_uid != os.getuid()):
        raise ValueError("private_cache_directory_required")
    if not isinstance(body, str) or len(body.encode()) > MAX_BYTES:
        raise ValueError("invalid_source_size")
    key = hashlib.sha256(json.dumps([
        "source-metrics-v1", version("tree-sitter"), version("tree-sitter-python"),
        version("ast-grep-py"), hashlib.sha256(body.encode()).hexdigest()
    ], separators=(",", ":")).encode()).hexdigest()
    with Cache(str(path), size_limit=CACHE_LIMIT) as cache:
        raw = cache.get(key)
        if isinstance(raw, bytes):
            try:
                value = json.loads(raw)
                if (isinstance(value, dict) and set(value) == {"symbol_count", "function_count"}
                        and all(type(n) is int and 0 <= n <= MAX_NODES for n in value.values())):
                    return value
            except (TypeError, ValueError):
                pass
        metrics = {"symbol_count": len(symbol_spans(body)), "function_count": structure_matches(body)}
        cache.set(key, json.dumps(metrics).encode(), expire=86400)
        return metrics
