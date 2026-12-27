"""Bounded, scoped Python symbol navigation for author workers.

Uses Python AST rather than requiring a new parser for the existing Python
codebase. Only approved source text is indexed; no repository scan or I/O.
The cache is process-local and keyed by immutable source, never model results.
"""
import ast
from functools import lru_cache
import re

MAX_SOURCE_BYTES = 100_000
MAX_SYMBOLS = 128
MAX_HINTS = 12
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

@lru_cache(maxsize=32)
def symbols(source):
    if not isinstance(source, str) or len(source.encode()) > MAX_SOURCE_BYTES:
        return ()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return ()
    result = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            result.append((node.name, node.lineno, node.end_lineno or node.lineno))
            if len(result) > MAX_SYMBOLS:
                return ()
    return tuple(sorted(result, key=lambda row: (row[1], row[0])))

def task_hints(task, source):
    # Match explicit identifiers from the approved task, not free-form code
    # comments. Hints are advisory and never replace the actual source.
    text = " ".join(value for key in ("title", "text")
                    if isinstance(value := task.get(key), str))
    terms = set(WORD.findall(text[:16000]))
    rows = []
    for path, body in sorted(source.items()):
        if not path.endswith(".py") or not isinstance(body, str):
            continue
        if len(body.encode()) > MAX_SOURCE_BYTES:
            continue
        for name, first, last in symbols(body):
            if name in terms:
                rows.append({"path": path, "symbol": name, "start": first, "end": last})
                if len(rows) == MAX_HINTS:
                    return rows
    return rows
