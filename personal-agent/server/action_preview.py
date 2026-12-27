"""Server-side shadow policy: model text cannot run actions or approve itself."""
from pathlib import Path
import sqlite3
import sys

# app.py is also a directly executable script, not only a package module.
ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from guard.guarded_dispatch import GuardError, TrustedContext, parse_and_guard, route

MEMO_PREFIX = "메모 검색:"


def is_candidate(reply):
    return isinstance(reply, str) and reply.lstrip().startswith("{")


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
    try:
        proposal = parse_and_guard(reply)
    except GuardError as e:
        return {"mode":"shadow", "action":"abstain", "reason":str(e),
                "conditionVerified":False, "evidenceVerified":False}
    requested = (user_message[len(MEMO_PREFIX):].strip()
                 if isinstance(user_message,str) and user_message.startswith(MEMO_PREFIX) else "")
    condition = (proposal.intent=="memo_search" and bool(requested)
                 and requested == proposal.slots["query"])
    evidence = False
    if condition and con is not None:
        try:
            row = con.execute("SELECT 1 FROM memories WHERE consent=1 AND scope='user' "
                              "AND body=? LIMIT 1", (requested,)).fetchone()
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
