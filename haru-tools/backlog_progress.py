"""UX-17: evidence ledger for the canonical 372 HARU work items.

It counts explicitly supplied, baseline-bound receipts and dependencies.
It is not a reviewer, independent GitHub verifier, deployment report or
authorization to execute any task. Empty evidence never implies completion.
"""
import argparse
import json
from pathlib import Path
import re
import sys

SHA = re.compile(r"[0-9a-f]{40}\Z")
EVIDENCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}\Z")
MAX_BYTES = 1024*1024
ROOT = Path(__file__).resolve().parents[1]
CATALOGS = ("HARU_BACKLOG_300.json","HARU_USER_WORKFLOWS.json")
RECEIPT_FIELDS = {"task_id","staging_sha","commit_sha","evidence_id","outcome","independent_review"}


def _valid_sha(value):
    return type(value) is str and bool(SHA.fullmatch(value))


def _unique(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError("duplicate_json_key")
        result[key]=value
    return result


def load_catalogs(paths):
    tasks={}
    for path in paths:
        doc=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=_unique)
        rows=doc.get("items")
        if not isinstance(rows,list) or not isinstance(doc.get("order"),list):
            raise ValueError("invalid_catalog")
        ids=[]
        for row in rows:
            if not isinstance(row,dict) or type(row.get("id")) is not str or row["id"] in tasks:
                raise ValueError("duplicate_task_id")
            deps=row.get("depends_on")
            if not isinstance(deps,list) or any(type(dep) is not str for dep in deps) or len(deps)!=len(set(deps)):
                raise ValueError("invalid_dependencies")
            tasks[row["id"]]=tuple(deps);ids.append(row["id"])
        if len(ids)!=len(doc["order"]) or set(ids)!=set(doc["order"]):
            raise ValueError("catalog_order_mismatch")
    if any(dep not in tasks for deps in tasks.values() for dep in deps):
        raise ValueError("unknown_dependency")
    # Topological traversal both rejects cycles and produces deterministic order.
    order=[];remaining=dict(tasks)
    resolved=set()
    while remaining:
        ready=sorted(task for task,deps in remaining.items() if set(deps)<=resolved)
        if not ready: raise ValueError("cyclic_dependencies")
        for task in ready:
            order.append(task);resolved.add(task);remaining.pop(task)
    return tasks,order


def progress(tasks,order,document):
    if not isinstance(document,dict) or set(document)!={"staging_sha","receipts"}:
        raise ValueError("invalid_ledger")
    base=document["staging_sha"];rows=document["receipts"]
    if not _valid_sha(base) or not isinstance(rows,list) or len(rows)>5000:
        raise ValueError("invalid_ledger")
    evidence={}
    stale=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!=RECEIPT_FIELDS:
            raise ValueError("invalid_receipt")
        task=row["task_id"];eid=row["evidence_id"];outcome=row["outcome"]
        if (type(task) is not str or task not in tasks or type(eid) is not str or not EVIDENCE_ID.fullmatch(eid)
            or not _valid_sha(row["staging_sha"]) or not _valid_sha(row["commit_sha"])
            or outcome not in ("passed","failed","pending") or type(row["independent_review"]) is not bool):
            raise ValueError("invalid_receipt")
        if row["staging_sha"]!=base:
            stale.add(task);continue
        identity=(task,row["commit_sha"],outcome,row["independent_review"])
        previous=evidence.setdefault(eid,identity)
        if previous!=identity:
            raise ValueError("conflicting_evidence_identity")
    by_task={}
    for identity in evidence.values():
        task,commit,outcome,review=identity
        by_task.setdefault(task,set()).add((commit,outcome,review))
    states={};complete=set()
    for task in order:
        candidates=by_task.get(task,set())
        if not candidates:
            state="stale" if task in stale else "no_evidence"
        elif len(candidates)!=1:
            state="conflicting_evidence"
        else:
            _,outcome,review=next(iter(candidates))
            if outcome=="failed":state="failed"
            elif outcome!="passed" or not review:state="awaiting_review"
            elif not set(tasks[task])<=complete:state="dependency_blocked"
            else:state="recorded_complete";complete.add(task)
        states[task]=state
    counts={state:sum(x==state for x in states.values()) for state in
            ("recorded_complete","awaiting_review","dependency_blocked","failed","conflicting_evidence","stale","no_evidence")}
    return {"catalog_item_count":len(tasks),"recorded_complete_count":len(complete),
            "counts":counts,"states":states,"staging_sha":base,
            "independently_verified_by_this_tool":False,
            "deployment_verified":False,"execution_authorized":False}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        paths=[ROOT/"personal-agent"/"backlog"/name for name in CATALOGS]
        tasks,order=load_catalogs(paths)
        raw=sys.stdin.buffer.read(MAX_BYTES+1)
        if not 0<len(raw)<=MAX_BYTES:raise ValueError("invalid_ledger_size")
        ledger=json.loads(raw.decode("utf-8"),object_pairs_hook=_unique)
        report=progress(tasks,order,ledger)
    except (OSError,UnicodeError,ValueError,KeyError,TypeError,RecursionError):
        print("invalid_backlog_evidence",file=sys.stderr);return 2
    print(json.dumps(report,sort_keys=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
