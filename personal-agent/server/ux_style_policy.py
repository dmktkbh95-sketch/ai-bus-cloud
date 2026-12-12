"""Explicit presentation preferences, not execution permissions."""
from dataclasses import dataclass
@dataclass(frozen=True)
class StylePolicy:
    language: str = "ko"
    detail: str = "normal"
    format: str = "prose"

def resolve_style(preferences: dict) -> StylePolicy:
    allowed = {"language":{"ko","en"},"detail":{"brief","normal","detailed"},
               "format":{"prose","table","structured"}}
    if set(preferences)-set(allowed):
        raise ValueError("unknown presentation preference")
    for key,value in preferences.items():
        if not isinstance(value,str) or value not in allowed[key]:
            raise ValueError("invalid presentation preference")
    return StylePolicy(**preferences)
