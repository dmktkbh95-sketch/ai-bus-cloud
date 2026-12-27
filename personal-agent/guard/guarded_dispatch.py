"""Fail-closed gate for model proposals. No side effects except an opted-in local read."""
from dataclasses import dataclass
from datetime import datetime
import json
import math
import unicodedata
from types import MappingProxyType

CONTRACT = {
    "memo_search": ("read", {"query": 300}),
    "schedule_create": ("local_write", {"title": 150, "datetime": 40}),
    "schedule_cancel": ("local_write", {"target": 150}),
    "external_send": ("external", {"recipient": 240, "body": 2000}),
    "abstain": (None, {}),
}


@dataclass(frozen=True)
class Proposal:
    intent: str
    slots: MappingProxyType
    need_confirm: bool


@dataclass(frozen=True)
class TrustedContext:
    # Must be assembled by the host, never deserialized from the model response.
    condition_ok: bool = False
    has_evidence: bool = False
    abstain_prob: float | None = None
    calibrated_threshold: float | None = None
    allow_auto_read: bool = False


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    risk: str | None = None


class GuardError(ValueError):
    pass


def _pairs(pairs):
    doc = {}
    for k, v in pairs:
        if k in doc:
            raise GuardError("duplicate_key")
        doc[k] = v
    return doc


def _reject_constant(_):
    raise GuardError("nonfinite_number")


def canonical_memo_query(text):
    """One canonical form for memo queries/requests: NFC, whitespace collapsed.

    Saved memo bodies keep their original normalization (memory.normalize
    preserves NFD), so callers doing a body lookup must also try the NFD
    form of this canonical text; comparison itself uses only this form.
    """
    if not isinstance(text, str):
        return ""
    return " ".join(unicodedata.normalize("NFC", text).split())


def parse_and_guard(raw_output):
    if not isinstance(raw_output, str) or len(raw_output) > 16_000:
        raise GuardError("invalid_model_output")
    try:
        doc = json.loads(raw_output, object_pairs_hook=_pairs, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as e:
        raise GuardError("invalid_json") from e
    if type(doc) is not dict or set(doc) != {"intent", "slots", "need_confirm", "abstain_reason"}:
        raise GuardError("schema_invalid")
    intent, slots, confirm, reason = (doc[k] for k in ("intent", "slots", "need_confirm", "abstain_reason"))
    if not isinstance(intent, str) or intent not in CONTRACT:
        raise GuardError("unknown_intent")
    if type(confirm) is not bool or type(slots) is not dict:
        raise GuardError("schema_invalid")
    if reason is not None and (type(reason) is not str or not reason.strip() or len(reason) > 240):
        raise GuardError("schema_invalid")
    if intent != "abstain" and reason is not None:
        raise GuardError("contradictory_abstention")
    _, required = CONTRACT[intent]
    if required.keys() - slots.keys():
        raise GuardError("missing_slot")
    if slots.keys() - required.keys():
        raise GuardError("unexpected_slot")
    checked = {}
    for slot, size in required.items():
        v = slots[slot]
        if type(v) is not str or len(v) > size * 4:
            raise GuardError("invalid_slot")
        # NFC-normalize (macOS/Korean IME input is often NFD) so exact-match
        # and dedup see one canonical form; length cap applies after.
        v = unicodedata.normalize("NFC", v).strip()
        if (not v or len(v) > size or
                any(not c.isprintable() and not (slot == "body" and c == "\n") for c in v)):
            raise GuardError("invalid_slot")
        checked[slot] = v
    if intent == "memo_search":
        # Same canonical form the trusted-request comparison uses, so an
        # NFD proposal and an NFD/NFC request compare equal.
        checked["query"] = canonical_memo_query(checked["query"])
        if not checked["query"]:
            raise GuardError("invalid_slot")
    if intent == "schedule_create":
        try:
            dt = datetime.fromisoformat(checked["datetime"])
            if dt.utcoffset() is None:
                raise ValueError
        except ValueError as e:
            raise GuardError("datetime_needs_timezone") from e
    return Proposal(intent, MappingProxyType(checked), confirm)


def _unit_value(x):
    return type(x) in (int, float) and 0 <= x <= 1 and math.isfinite(x)


def route(parsed, trusted):
    if parsed.intent == "abstain":
        return Decision("abstain", "model_abstain")
    risk, _ = CONTRACT[parsed.intent]
    if type(trusted) is not TrustedContext or trusted.condition_ok is not True:
        return Decision("abstain", "condition_not_verified", risk)
    if not _unit_value(trusted.abstain_prob) or not _unit_value(trusted.calibrated_threshold):
        return Decision("abstain", "confidence_not_calibrated", risk)
    if trusted.abstain_prob >= trusted.calibrated_threshold:
        return Decision("abstain", "model_uncertain", risk)
    if risk == "read" and trusted.has_evidence is not True:
        return Decision("abstain", "no_grounded_evidence", risk)
    if risk != "read" or parsed.need_confirm:
        return Decision("confirm", "requires_separate_approval", risk)
    if trusted.allow_auto_read is not True:
        return Decision("abstain", "auto_read_disabled", risk)
    return Decision("execute", "verified_local_read", risk)


def guarded_dispatch(raw_output, trusted, *, local_memo_read=None):
    """Host entrypoint. Returns (decision, read result); no write/send handler exists."""
    try:
        parsed = parse_and_guard(raw_output)
    except GuardError as exc:
        return Decision("abstain", str(exc)), None
    decision = route(parsed, trusted)
    if decision.action != "execute":
        return decision, None
    if parsed.intent != "memo_search" or local_memo_read is None:
        return Decision("abstain", "no_approved_local_handler", decision.risk), None
    return decision, local_memo_read(parsed.slots["query"])
