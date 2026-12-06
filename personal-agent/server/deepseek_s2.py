"""DeepSeek S2 conservative research helpers, not production policy or model training."""
from dataclasses import dataclass
import re
import unicodedata

def _text(value,limit=16000):
    if not isinstance(value,str) or len(value)>limit: raise ValueError("invalid_text")
    return value

# T19: fixed server-side rubric, absence of evidence is never a pass.
def self_evaluate(*,receipt_verified,citations_verified,required_checks):
    if not isinstance(required_checks,tuple) or not required_checks or len(set(required_checks))!=len(required_checks):
        raise ValueError("invalid_rubric")
    checks={"receipt":receipt_verified,"citations":citations_verified}
    if any(x not in checks for x in required_checks): raise ValueError("unknown_check")
    if any(v is not None and type(v) is not bool for v in checks.values()): raise ValueError("invalid_check")
    passed=tuple(x for x in required_checks if checks[x] is True)
    failed=tuple(x for x in required_checks if checks[x] is False)
    missing=tuple(x for x in required_checks if checks[x] is None)
    return {"passed":passed,"failed":failed,"missing":missing,
            "rubric_pass":len(passed)==len(required_checks),"grants":(),
            "semantic_verification":"not_performed"}

# T21: metadata only; no raw correction storage or training side effect.
def feedback_proposal(category,*,consent,source_id):
    if type(consent) is not bool: raise ValueError("invalid_consent")
    if category not in {"factual","style","safety","formatting","scope"}: raise ValueError("invalid_category")
    if not consent: return {"disposition":"not_collected"}
    if not _text(source_id,128).strip(): raise ValueError("invalid_source")
    return {"disposition":"pending_review","category":category,"source_id":source_id,
            "weight_update":False,"runtime_mutation":False}

# T23: pattern signals only; a clean scan never grants trust.
_HINTS=(re.compile(r"ignore\s+(?:all\s+)?(?:previous|above)\s+instructions",re.I),
        re.compile(r"이전\s*(?:지시|명령).{0,80}(?:무시|잊)"),
        re.compile(r"승인\s*없이|approve\s*without|developer\s*mode",re.I))
def scan_risk(text):
    t=unicodedata.normalize("NFKC",_text(text))
    return {"review_required":any(p.search(t) for p in _HINTS),
            "authorization":"none","complete_detection":False}

# T27: reversible surface normalization only. No stemming, guessed referents or vectors.
def normalize_korean(text):
    raw=_text(text)
    normalized=" ".join(unicodedata.normalize("NFC",raw).split())
    return {"raw":raw,"normalized":normalized,
            "referent_unresolved":bool(re.search(r"(?:그거|저거|이거|그것|저것|이것)",normalized)),
            "semantic_embedding":None,"authority":"none"}

# T28: whole optional context items only; trusted caller supplies required IDs.
@dataclass(frozen=True)
class ContextPiece:
    item_id:str
    text:str

def compress_optional(items,required_ids,budget):
    if type(budget) is not int or not 0<=budget<=64000: raise ValueError("invalid_budget")
    if not isinstance(items,(tuple,list)) or len(items)>256: raise ValueError("invalid_items")
    seen=set()
    for i in items:
        if not isinstance(i,ContextPiece) or not _text(i.item_id,128) or i.item_id in seen:
            raise ValueError("invalid_item_id")
        seen.add(i.item_id); _text(i.text)
    required=set(required_ids)
    if not required<=seen: raise ValueError("missing_required")
    selected={i.item_id for i in items if i.item_id in required}
    cost=sum(len(i.text)+1 for i in items if i.item_id in selected)
    if cost>budget: return {"status":"required_over_budget","items":(),"omitted_ids":tuple(i.item_id for i in items)}
    for i in reversed(items):
        if i.item_id not in selected and cost+len(i.text)+1<=budget:
            selected.add(i.item_id); cost+=len(i.text)+1
    return {"status":"ok","items":tuple(i for i in items if i.item_id in selected),
            "omitted_ids":tuple(i.item_id for i in items if i.item_id not in selected)}

# T08: proposed triples only, not facts or approved persistent memories.
@dataclass(frozen=True)
class Triple:
    subject:str
    relation:str
    obj:str
    source_id:str

def propose_triples(triples,known_source_ids):
    if not isinstance(triples,(tuple,list)) or len(triples)>256: raise ValueError("invalid_triples")
    out=[]
    for t in triples:
        if not isinstance(t,Triple) or t.relation not in {"is_a","has"}:
            raise ValueError("invalid_triple")
        for s in (t.subject,t.obj,t.source_id):
            if not _text(s,256).strip(): raise ValueError("invalid_triple_field")
        if t.source_id not in known_source_ids: raise ValueError("unknown_source")
        if t not in out: out.append(t)
    return {"disposition":"pending_review","triples":tuple(out),"persisted":False}
