"""Read-only Open WebUI attachment projection for the HARU document bridge.

The host must authenticate the owner and retrieve the record using its
owner-scoped file store. This helper performs no lookup, I/O, upload, token
handling, authorization issuance or model call. Only extracted TXT/MD/CSV/JSON/LOG text
from the bound record is projected, never caller-supplied retrieval snippets.
"""
import base64
import re
from pathlib import PurePath
from collections.abc import Mapping

MAX_BYTES = 10 * 1024 * 1024
MAX_FILENAME = 200
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _reference(value):
    if (type(value) is not str or not value or value != value.strip()
            or CONTROL.search(value) or len(value) > 256):
        raise ValueError("invalid_reference")
    return value


def selected_file_id(files):
    """Validate one explicit local upload; ignore all client-supplied content."""
    if not isinstance(files, list) or len(files) != 1:
        raise ValueError("single_file_required")
    item = files[0]
    if not isinstance(item, Mapping) or item.get("type") != "file":
        raise ValueError("uploaded_file_required")
    return _reference(item.get("id"))


def prepare_text_upload(owner, file_id, record):
    """Build a local payload from a trusted lookup; fail on binding mismatch."""
    _reference(owner)
    _reference(file_id)
    if not isinstance(record, Mapping):
        raise ValueError("record_required")
    if _reference(record.get("id")) != file_id or _reference(record.get("user_id")) != owner:
        raise ValueError("record_binding_mismatch")
    filename = record.get("filename")
    if (type(filename) is not str or not filename or filename != filename.strip()
            or len(filename) > MAX_FILENAME or any(x in filename for x in ("/", "\\", ".."))
            or CONTROL.search(filename) or PurePath(filename).suffix.lower() not in (".txt", ".md", ".csv", ".json", ".log")):
        raise ValueError("invalid_filename")
    data = record.get("data")
    text = data.get("content") if isinstance(data, Mapping) else None
    if type(text) is not str or not text.strip() or len(text) > MAX_BYTES:
        raise ValueError("invalid_extracted_text")
    try:
        filename.encode("utf-8", errors="strict")
        raw = text.encode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise ValueError("invalid_unicode") from exc
    if len(raw) > MAX_BYTES:
        raise ValueError("file_too_large")
    return {"filename": filename, "content_b64": base64.b64encode(raw).decode("ascii")}
