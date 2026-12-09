"""Extract explicit user instructions without promoting assistant claims."""
from dataclasses import dataclass
@dataclass(frozen=True)
class Message:
    id: str
    role: str
    text: str

def instruction_candidates(messages: list[Message]) -> list[dict]:
    seen = set()
    result = []
    for m in messages:
        if m.role != "user" or not m.id or not m.text.strip():
            continue
        if m.id in seen:
            raise ValueError("duplicate message identity")
        seen.add(m.id)
        result.append({"source_id":m.id,"text":m.text,"state":"candidate","authorized":False})
    return result

def validate_citation(candidate: dict, messages: list[Message]) -> bool:
    return any(m.role == "user" and m.id == candidate.get("source_id")
               and m.text == candidate.get("text") for m in messages)
