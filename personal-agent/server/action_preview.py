"""Server-side shadow policy: model text cannot run actions or approve itself."""
from pathlib import Path
import sqlite3
import sys
import unicodedata

# app.py is also a directly executable script, not only a package module.
ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from guard.guarded_dispatch import (GuardError, TrustedContext, canonical_memo_query,
                                    parse_and_guard, route)

MEMO_PREFIX = "메모 검색:"

# Invisible prefix characters a model can prepend to dodge a naive "{" check.
_INVISIBLE_PREFIX = "\ufeff\u200b\u200c\u200d\u2060"
_ACTION_KEYS = ('"intent"', '"action"', '"tool"', '"tool_call"')


def _candidate_view(reply):
    """Return (view, bypassed): strip only invisible/space prefix chars.

    The raw reply is never mutated for parsing; a bypassed format is audited
    as shadow abstain and never promoted to a parseable proposal.
    """
    view = reply.lstrip(" \t\r\n" + _INVISIBLE_PREFIX)
    return view, view != reply.lstrip(" \t\r\n")


def is_candidate(reply):
    if not isinstance(reply, str):
        return False
    view, _ = _candidate_view(reply)
    if view.startswith("{"):
        return True
    if view.startswith("[{") and any(k in view[:512] for k in _ACTION_KEYS):
        return True
    if view.startswith("```"):
        first, _, rest = view.partition("\n")
        lang = first[3:].strip().lower()
        body = rest.lstrip(" \t\r\n" + _INVISIBLE_PREFIX)
        return lang in ("", "json", "action") and body.startswith(("{", "[{"))
    return False


def evidence_unavailable():
    return {"mode": "shadow", "action": "abstain", "reason": "evidence_store_unavailable",
            "conditionVerified": False, "evidenceVerified": False}


def preview_model_reply(reply, user_message, con):
    """Return a minimal audit result for a JSON-object candidate, or None.

    Auto-execution is disabled. A scoped, explicit search may only check whether
    an exact approved saved memo is present; no memo body is returned.
    """
    if not is_candidate(reply):
        return None
    view, bypassed = _candidate_view(reply)
    if bypassed or not view.startswith("{"):
        # Fenced/array/invisible-prefixed candidates are audit-only: record
        # the abstain, never normalize them into an executable proposal.
        return {"mode": "shadow", "action": "abstain",
                "reason": "noncanonical_candidate_format",
                "conditionVerified": False, "evidenceVerified": False}
    try:
        proposal = parse_and_guard(reply)
    except GuardError as e:
        return {"mode":"shadow", "action":"abstain", "reason":str(e),
                "conditionVerified":False, "evidenceVerified":False}
    # The trusted request may itself arrive NFD (macOS/Korean IME), prefix
    # included; canonicalize it exactly like the proposal query so the
    # comparison does not fail on normalization form alone.
    message_nfc = unicodedata.normalize("NFC", user_message) if isinstance(user_message, str) else ""
    requested_raw = (message_nfc[len(MEMO_PREFIX):]
                     if message_nfc.startswith(MEMO_PREFIX) else "")
    requested = canonical_memo_query(requested_raw)
    condition = (proposal.intent=="memo_search" and bool(requested)
                 and requested == proposal.slots["query"])
    evidence = False
    if condition and con is not None:
        # Saved bodies keep their original normalization (memory.normalize
        # preserves NFD) and whitespace-collapsed form, so look up the
        # canonical NFC form, its NFD twin, and the exact raw request.
        candidates = sorted({requested, unicodedata.normalize("NFD", requested),
                             requested_raw.strip(),
                             unicodedata.normalize("NFD", requested_raw.strip())} - {""})
        placeholders = ",".join("?" * len(candidates))
        try:
            row = con.execute("SELECT 1 FROM memories WHERE consent=1 AND scope='user' "
                              f"AND body IN ({placeholders}) LIMIT 1", candidates).fetchone()
            evidence = row is not None
        except sqlite3.Error:
            return evidence_unavailable()
    trusted = TrustedContext(condition_ok=condition,has_evidence=evidence,
                             abstain_prob=None,calibrated_threshold=None,allow_auto_read=False)
    decision = route(proposal,trusted)
    if decision.action == "execute":
        # Defense in depth in case a future route implementation changes.
        action, reason = "abstain", "shadow_execution_disabled"
    else:
        action, reason = decision.action, decision.reason
    return {"mode":"shadow","action":action,"reason":reason,
            "conditionVerified":condition,"evidenceVerified":evidence}
