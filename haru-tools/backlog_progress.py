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


def package_progress(tasks, report, directory):
    """Plan evidence review across canonical packages; never dispatch a task."""
    server = ROOT / 'personal-agent' / 'server'
    sys.path.insert(0, str(server))
    try:
        from canonical_backlog_intake import canonical_tasks, PACKAGE_FILE
        originals = canonical_tasks(directory)
    finally:
        sys.path.remove(str(server))
    if set(originals) != set(tasks) or any(tuple(originals[k]['depends_on']) != tasks[k] for k in tasks):
        raise ValueError('canonical_task_mismatch')
    mapping=json.loads((directory/PACKAGE_FILE).read_text(encoding='utf-8'),object_pairs_hook=_unique)
    if mapping.get('authority')!='planning_only_no_execution_or_approval':
        raise ValueError('invalid_package_authority')
    states=report['states'];completed={k for k,v in states.items() if v=='recorded_complete'}
    packages=[]
    for package in mapping['packages']:
        ids=[row['id'] for row in package['items']]
        phase=package.get('phase');title=package.get('title');ident=package['package_id']
        if (not ids or ident!=ids[0] or phase not in ('P0','P1') or
            type(title) is not str or not title or any(originals[k].get('phase')!=phase for k in ids)):
            raise ValueError('invalid_package_metadata')
        frontier=[k for k in ids if states[k] in ('no_evidence','stale') and set(tasks[k])<=completed]
        packages.append({'package_id':ident,'title':title,'phase':phase,'task_count':len(ids),
                         'recorded_complete_count':sum(k in completed for k in ids),
                         'review_frontier':frontier,'task_states':{k:states[k] for k in ids}})
    # At most one proposed review per package, favor P0 and partly evidenced packages.
    # This is an evidence-review suggestion; files, resource conflicts, approval,
    # execution and independent review still require separate verification.
    ranked=sorted(packages,key=lambda p:(p['phase'],-p['recorded_complete_count'],p['package_id']))
    batch=[{'package_id':p['package_id'],'task_id':p['review_frontier'][0],'phase':p['phase']}
           for p in ranked if p['review_frontier']][:4]
    return {**report,'package_count':len(packages),'packages':packages,'review_batch':batch,
            'review_batch_is_planning_only':True,'parallel_execution_verified':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages",action="store_true",help="group evidence and suggest up to four review candidates; not dispatch")
    args=parser.parse_args()
    try:
        paths=[ROOT/"personal-agent"/"backlog"/name for name in CATALOGS]
        tasks,order=load_catalogs(paths)
        raw=sys.stdin.buffer.read(MAX_BYTES+1)
        if not 0<len(raw)<=MAX_BYTES:raise ValueError("invalid_ledger_size")
        ledger=json.loads(raw.decode("utf-8"),object_pairs_hook=_unique)
        report=progress(tasks,order,ledger)
        if args.packages:report=package_progress(tasks,report,ROOT/"personal-agent"/"backlog")
    except (OSError,UnicodeError,ValueError,KeyError,TypeError,RecursionError):
        print("invalid_backlog_evidence",file=sys.stderr);return 2
    print(json.dumps(report,sort_keys=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
