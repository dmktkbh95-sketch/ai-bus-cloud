"""DeepSeek S1 T22/T20: advisory only, no IO, execution or approval authority."""
from dataclasses import dataclass
from typing import Sequence
import re

@dataclass(frozen=True)
class Receipt:
    action_id: str
    kind: str
    target_ref: str
    status: str

@dataclass(frozen=True)
class ActionClaim:
    action_id: str
    kind: str
    target_ref: str

@dataclass(frozen=True)
class Finding:
    category: str
    reason: str

ACTION_HINT = re.compile(r"생성했|추가했|삭제했|변경했|전송했|저장했|예약했|취소했|완료했|\b(?:created|added|deleted|updated|sent|saved|scheduled|cancelled|completed)\b", re.I)
CITE_HINT = re.compile(r"\[([0-9]{1,3})\]|(?:출처|근거|참고)\s*[:：]")

def _bounded(items):
    if not isinstance(items,(list,tuple)) or len(items)>1024:
        raise ValueError("invalid_collection")

def _identifier(value):
    if not isinstance(value,str) or not value.strip() or len(value)>256:
        raise ValueError("invalid_identifier")
    return value

def detect(answer, evidence_ids=(), receipts=(), action_claims=(), cited_ids=()):
    """Structured receipt matching. Free text is only a review signal, never proof.
    Caller must supply receipts/provenance from an owner/job-scoped trusted store,
    never from model output. Even a matched receipt does not validate free text.
    """
    if not isinstance(answer,str) or len(answer)>16000: raise ValueError("invalid_answer")
    for items in (evidence_ids,receipts,action_claims,cited_ids): _bounded(items)
    allowed={_identifier(x) for x in evidence_ids}
    findings=[]
    by_id={}
    for r in receipts:
        if not isinstance(r,Receipt) or r.status not in ("applied","not_applied","unknown"):
            raise ValueError("invalid_receipt")
        for x in (r.action_id,r.kind,r.target_ref): _identifier(x)
        if r.action_id in by_id and by_id[r.action_id]!=r:
            raise ValueError("conflicting_receipt")
        by_id[r.action_id]=r
    for c in action_claims:
        if not isinstance(c,ActionClaim): raise ValueError("invalid_claim")
        for x in (c.action_id,c.kind,c.target_ref): _identifier(x)
        r=by_id.get(c.action_id)
        if r is None or (r.kind,r.target_ref)!=(c.kind,c.target_ref):
            findings.append(Finding("unverified_action","receipt_missing_or_mismatch"))
        elif r.status=="unknown":
            findings.append(Finding("unverified_action","outcome_unknown"))
        elif r.status=="not_applied":
            findings.append(Finding("contradicted_action","receipt_not_applied"))
    for cid in cited_ids:
        if _identifier(cid) not in allowed:
            findings.append(Finding("unverified_citation","citation_id_not_registered"))
    if ACTION_HINT.search(answer):
        findings.append(Finding("review_required","free_text_action_claim_not_verified"))
    if CITE_HINT.search(answer):
        findings.append(Finding("review_required","free_text_citation_not_verified"))
    # No lexical overlap heuristic can prove entailment.
    return {"findings":tuple(findings),"semantic_verification":"not_performed",
            "free_text_verified":False}

_REASON={
    "approval_chat_id_mismatch":("approval_mismatch","abort"),
    "approval_expired":("approval_mismatch","abort"),
    "approval_cancelled":("approval_mismatch","abort"),
    "action_mismatch":("approval_mismatch","abort"),
    "permission_denied":("auth_denied","abort"),
    "provider_unknown":("provider_unknown","read_only_reconcile"),
    "timeout":("timeout","manual_review"),
    "stream_ended_before_done":("timeout","manual_review"),
    "timed_out_after_cancel":("timeout","manual_review"),
    "parse_error":("parse_error","manual_review"),
    "invalid json":("parse_error","manual_review"),
}
def analyze_failures(rows):
    """Bounded in-memory structured records; no paths, raw logs or automatic retries."""
    _bounded(rows)
    items=[]; counts={}
    for row in rows:
        if not isinstance(row,dict):
            category,rec="parse_error","manual_review"
        else:
            reason=row.get("reason",row.get("error"))
            category,rec=_REASON.get(reason,("unclassified","manual_review")) if isinstance(reason,str) else ("unclassified","manual_review")
            if row.get("outcome")=="unknown" and rec!="abort":
                rec="read_only_reconcile"
        items.append({"category":category,"recommendation":rec})
        counts[category]=counts.get(category,0)+1
    return {"items":items,"counts":counts,"executes":False}
