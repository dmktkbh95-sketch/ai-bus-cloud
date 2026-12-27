"""Aider-inspired exact search/replace format, no external tools or model calls."""
import ast

MAX_FILE_BYTES = 100000
MAX_EDITS = 32

def edit_schema():
    return {"type": "array", "maxItems": MAX_EDITS, "items": {
        "type": "object", "properties": {"search": {"type": "string"},
                                        "replace": {"type": "string"}},
        "required": ["search", "replace"], "additionalProperties": False}}

def reconstruct(source, edits):
    if not isinstance(edits, dict) or edits.keys() != source.keys():
        raise ValueError("edit_scope_mismatch")
    result = {}
    for path, original in source.items():
        blocks = edits[path]
        if not isinstance(blocks, list) or len(blocks) > MAX_EDITS:
            raise ValueError("invalid_edit_blocks")
        if original is not None and not isinstance(original, str):
            raise ValueError("invalid_source")
        if original is None and (len(blocks) != 1 or not isinstance(blocks[0], dict)
                                 or blocks[0].get("search") != ""):
            raise ValueError("new_file_requires_single_creation")
        value = original if original is not None else ""
        for block in blocks:
            if not isinstance(block, dict) or set(block) != {"search", "replace"}:
                raise ValueError("invalid_edit_block")
            old, new = block["search"], block["replace"]
            if not isinstance(old, str) or not isinstance(new, str):
                raise ValueError("invalid_edit_text")
            if len(new.encode()) > MAX_FILE_BYTES or len(old.encode()) > MAX_FILE_BYTES:
                raise ValueError("edit_size_limit")
            if original is None:
                value = new
            else:
                # Reject overlapping matches as well as ordinary duplicates.
                first = value.find(old)
                if not old or first < 0 or value.find(old, first + 1) >= 0:
                    raise ValueError("edit_anchor_not_unique")
                value = value[:first] + new + value[first + len(old):]
            if len(value.encode()) > MAX_FILE_BYTES:
                raise ValueError("edit_size_limit")
        if path.endswith(".py"):
            ast.parse(value, filename=path)
        result[path] = value
    if all(result[path] == source[path] for path in source):
        raise ValueError("no_code_change")
    return result
