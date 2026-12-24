"""Canonical identity for equivalent task text received through different channels."""
import hashlib
import unicodedata


def task_identity(text: str) -> str:
    if not isinstance(text, str):
        raise ValueError("task text must be a non-empty string")
    normalized = unicodedata.normalize("NFC", " ".join(text.casefold().split()))
    if not normalized:
        raise ValueError("task text must be a non-empty string")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
