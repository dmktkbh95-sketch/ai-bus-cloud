"""Gemini W0 / Reasoner v2 candidate. Pure decisions; no remote execution or approval authority."""
from dataclasses import dataclass
from typing import Protocol
import json
import math
from pathlib import Path

HEAVY=frozenset(("vision","stt","tts","video","desktop_ui","model_inference"))
CONTROL=frozenset(("research_metadata","planning","observability","document_light","queue","chat"))
MIN_RAM={"document_light":128,"chat":256,"planning":128}
TRUST=frozenset(("user_direct","local_observed","external_untrusted"))
MODALITIES=frozenset(("text","screen","video","audio","doc","search","memory"))

def _int(value,name,maximum=1_048_576):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(name)
    return value

@dataclass(frozen=True)
class TaskEnvelope:
    task_id:str
    kind:str
    est_ram_mb:int
    requires_gpu:bool=False
    requires_device:bool=False

def route_task(env,ec2_free_ram_mb,local_online,android_online):
    free=_int(ec2_free_ram_mb,"free_ram")
    est=max(_int(env.est_ram_mb,"estimated_ram"),MIN_RAM.get(env.kind,64))
    if any(type(x) is not bool for x in (env.requires_gpu,env.requires_device,local_online,android_online)):
        raise ValueError("invalid_flags")
    if env.kind not in HEAVY | CONTROL | {"android_ui"}:
        raise ValueError("unknown_task_kind")
    if env.requires_device or env.kind=="android_ui":
        if env.requires_gpu or env.kind in HEAVY:
            raise ValueError("conflicting_node_requirements")
        if not android_online: raise RuntimeError("android_edge_offline")
        return "android_edge"
    if env.requires_gpu or env.kind in HEAVY or est>384 or free<max(256,est+128):
        if not local_online: raise RuntimeError("local_heavy_offline")
        return "local_heavy"
    return "ec2_control"

@dataclass(frozen=True)
class AdmissionDecision:
    allow:bool
    max_concurrency:int
    reason:str

def decide_admission(mem_avail_mb,est_ram_mb,running):
    free=_int(mem_avail_mb,"free_ram")
    est=_int(est_ram_mb,"estimated_ram")
    running=_int(running,"running")
    if free<256: return AdmissionDecision(False,0,"low_memory_shed")
    # Existing HARU worker is single-threaded; never increase concurrency here.
    if running>=1: return AdmissionDecision(False,1,"concurrency_cap")
    if free-max(128,est)<200: return AdmissionDecision(False,1,"headroom_insufficient")
    return AdmissionDecision(True,1,"ok")

def read_mem_available_mb(path=Path("/proc/meminfo")):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("MemAvailable:"):
            parts=line.split()
            if len(parts)!=3 or parts[2]!="kB": raise ValueError("invalid_meminfo")
            return _int(int(parts[1])//1024,"free_ram")
    raise ValueError("MemAvailable_missing")

@dataclass(frozen=True)
class ContextItem:
    item_id:str
    modality:str
    trust_tier:str
    content:str

@dataclass(frozen=True)
class ReasonerContext:
    job_id:str
    conversation_id:str
    persona_id:str
    items:tuple[ContextItem,...]
    evidence_ids:tuple[str,...]

def make_context_item(item_id,modality,content,*,server_provenance):
    # Call only from trusted server adapters; never deserialize model-provided provenance.
    if modality not in MODALITIES or server_provenance not in TRUST: raise ValueError("invalid_context")
    if not isinstance(content,str) or len(content)>16000: raise ValueError("invalid_content")
    tier="external_untrusted" if modality in {"screen","search","doc","memory"} else server_provenance
    return ContextItem(item_id,modality,tier,content)

@dataclass(frozen=True)
class ActionProposal:
    tool:str
    args_json:str
    rationale:str
    cited_evidence_ids:tuple[str,...]
    next_suggestion:str=""

class ReasonerPort(Protocol):
    def propose(self,ctx:ReasonerContext)->ActionProposal: ...

def validate_proposal(proposal,ctx,allowed_tools):
    """Return data only. No executor, approval token, actionHash, state mutation or commit."""
    if not isinstance(proposal,ActionProposal) or proposal.tool not in allowed_tools:
        raise ValueError("unregistered_tool")
    if not isinstance(proposal.args_json,str) or len(proposal.args_json)>16000: raise ValueError("args_size")
    def no_constant(_): raise ValueError("nonfinite_number")
    def pairs(items):
        d={}
        for k,v in items:
            if k in d: raise ValueError("duplicate_key")
            d[k]=v
        return d
    args=json.loads(proposal.args_json,parse_constant=no_constant,object_pairs_hook=pairs)
    if not isinstance(args,dict): raise ValueError("args_not_object")
    def check(value,depth=0):
        if depth>12: raise ValueError("args_depth")
        if isinstance(value,dict):
            for k,v in value.items():
                if k.lower().replace("_","") in {"approvaltoken","actionhash","requiresapproval","modelwantsapproval","cancelrequestedat","state","outcome"}:
                    raise ValueError("reserved_authority_field")
                check(v,depth+1)
        elif isinstance(value,list):
            for v in value: check(v,depth+1)
        elif isinstance(value,float) and not math.isfinite(value): raise ValueError("nonfinite_number")
    check(args)
    if not set(proposal.cited_evidence_ids).issubset(ctx.evidence_ids): raise ValueError("unknown_evidence")
    # Existing server must validate tool-specific args and generate its own approval/hash.
    return {"tool":proposal.tool,"args":args,"cited_evidence_ids":list(proposal.cited_evidence_ids),
            "disposition":"proposal_only"}

def observation_event(stage,status,latency_ms,rss_mb):
    """Fixed vocabulary and numeric metrics only; never accept arbitrary log detail."""
    if stage not in {"route","admission","propose","verify"} or status not in {"ok","blocked","unknown","failed"}:
        raise ValueError("invalid_event")
    return {"stage":stage,"status":status,"latency_ms":_int(latency_ms,"latency",86400000),
            "rss_mb":_int(rss_mb,"rss")}
