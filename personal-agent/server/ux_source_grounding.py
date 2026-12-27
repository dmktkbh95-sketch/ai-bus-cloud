"""Extract explicit user instructions without promoting assistant claims."""
from collections import Counter
from dataclasses import dataclass
@dataclass(frozen=True)
class Message:
    id: str
    role: str
    text: str


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def instruction_candidates(messages: list[Message]) -> list[dict]:
    # Identity belongs to the full transcript, including non-user records.
    counts = Counter(m.id for m in messages if _nonblank(m.id))
    result = []
    for m in messages:
        if m.role != "user" or not _nonblank(m.id) or not _nonblank(m.text):
            continue
        if counts[m.id] != 1:
            raise ValueError("duplicate message identity")
        result.append({"source_id":m.id,"text":m.text,"state":"candidate","authorized":False})
    return result


def validate_citation(candidate: dict, messages: list[Message]) -> bool:
    key, text = candidate.get("source_id"), candidate.get("text")
    if not _nonblank(key) or not _nonblank(text):
        return False
    matches = [m for m in messages if m.id == key]
    return len(matches) == 1 and matches[0].role == "user" and matches[0].text == text
