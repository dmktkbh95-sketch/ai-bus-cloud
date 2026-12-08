"""DeepSeek T05: uncalibrated epistemic assessment, not authority or entailment.
Only trusted server adapters may supply provenance and relation labels.
"""
from dataclasses import dataclass
from enum import Enum
import math

class Decision(str,Enum):
    ANSWER="answer"
    HEDGE="hedge"
    ABSTAIN="abstain"

@dataclass(frozen=True)
class Evidence:
    source_id:str
    trust:float
    relation:str="neutral"

@dataclass(frozen=True)
class Policy:
    min_support:int=1
    max_contradict:int=0
    required_trust:float=.70
    hedge_band:float=.55

@dataclass(frozen=True)
class Assessment:
    decision:Decision
    heuristic_score:float
    reasons:tuple
    evidence_ids:tuple
    calibrated:bool=False

def _unit(x):
    if type(x) not in (float,int) or not 0<=x<=1:
        raise ValueError("invalid_unit_interval")
    return float(x)

def estimate(claim,evidence,policy=Policy()):
    if not isinstance(claim,str) or not claim.strip(): raise ValueError("empty_claim")
    if type(policy.min_support) is not int or not 1<=policy.min_support<=1024:
        raise ValueError("invalid_min_support")
    if type(policy.max_contradict) is not int or not 0<=policy.max_contradict<=1024:
        raise ValueError("invalid_max_contradict")
    _unit(policy.required_trust); _unit(policy.hedge_band)
    if not isinstance(evidence,(tuple,list)) or len(evidence)>1024:
        raise ValueError("invalid_evidence_size")
    unique={}
    for e in evidence:
        if not isinstance(e,Evidence) or not isinstance(e.source_id,str) or not e.source_id.strip() or len(e.source_id)>256:
            raise ValueError("invalid_evidence_id")
        _unit(e.trust)
        if e.relation not in ("supports","contradicts","neutral"):
            raise ValueError("invalid_relation")
        if e.source_id in unique and unique[e.source_id]!=e:
            return Assessment(Decision.ABSTAIN,0.,("conflicting_source_labels",),(e.source_id,))
        unique[e.source_id]=e
    s=[e for e in unique.values() if e.relation=="supports"]
    c=[e for e in unique.values() if e.relation=="contradicts"]
    ids=tuple(sorted(unique))
    if not unique: return Assessment(Decision.ABSTAIN,0.,("no_evidence",),ids)
    if len(c)>policy.max_contradict:
        return Assessment(Decision.ABSTAIN,0.,("contradiction_exceeds_policy",),ids)
    if len(s)<policy.min_support:
        return Assessment(Decision.ABSTAIN,0.,("insufficient_support",),ids)
    top=max(e.trust for e in s)
    # No count bonus: distinct source IDs do not prove independent sources.
    score=max(0.,min(1.,.6*top+.4*sum(e.trust for e in s)/len(s)-.15*len(c)))
    reasons=[]
    if top<policy.required_trust: reasons.append("low_top_trust")
    if score<policy.hedge_band: reasons.append("below_hedge_band")
    if c: reasons.append("unresolved_contradiction")
    return Assessment(Decision.HEDGE if reasons else Decision.ANSWER,score,tuple(reasons) or ("supported_by_supplied_labels",),ids)
