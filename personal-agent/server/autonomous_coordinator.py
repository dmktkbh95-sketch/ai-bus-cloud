"""Policy-bound, no-human-per-task coordinator for the existing isolated worker.

The host provisions one immutable reviewed catalog and its trusted digest.
No model can approve a new catalog, alter boundaries, publish to production or
reconcile an uncertain side effect. Each tick admits and executes at most one
eligible task. No valid work means idle, not an invented task or extra call.
"""
import autonomous_dev as dev
from dataclasses import dataclass

@dataclass(frozen=True)
class Entry:
    task: dev.ReviewedTask
    dependencies: tuple = ()
    priority: int = 100

def catalog_payload(entries):
    if not isinstance(entries,(tuple,list)) or not 1<=len(entries)<=256:
        raise ValueError("invalid_catalog_size")
    result={}
    for e in entries:
        if not isinstance(e,Entry) or type(e.priority) is not int or not 0<=e.priority<=1000:
            raise ValueError("invalid_entry")
        p=e.task.payload()
        ident=p["task_id"]
        if ident in result:
            raise ValueError("duplicate_task")
        if not isinstance(e.dependencies,tuple) or any(not isinstance(x,str) for x in e.dependencies) or len(set(e.dependencies))!=len(e.dependencies):
            raise ValueError("invalid_dependencies")
        result[ident]={"task":p,"dependencies":sorted(e.dependencies),"priority":e.priority}
    for ident,e in result.items():
        if ident in e["dependencies"] or set(e["dependencies"])-set(result):
            raise ValueError("invalid_dependency")
    remaining=set(result)
    ordered=set()
    while remaining:
        ready={i for i in remaining if set(result[i]["dependencies"])<=ordered}
        if not ready:
            raise ValueError("dependency_cycle")
        ordered|=ready
        remaining-=ready
    return [result[i] for i in sorted(result)]

def policy_digest(entries):
    return dev.digest(dev.canonical(catalog_payload(entries)))

def advance(con, entries, trusted_policy_digest, model, sandbox_verify,
            publish_draft, *, enabled=False):
    """No per-task user prompt. The authenticated host is the policy authority.

    Supply a pinned, independently reviewed digest from private host config;
    never derive the trusted digest from model proposals or incoming requests.
    The actual quota, sandbox, fixed tests and draft-only publishing must be
    enforced by independently configured host adapters. This is a coordinator,
    not a daemon or a permission grant. Use the existing worker's next tick.
    """
    if enabled is not True:
        return {"state":"disabled","calls":0}
    payload=catalog_payload(entries)
    if dev.digest(dev.canonical(payload))!=trusted_policy_digest:
        return {"state":"policy_blocked","calls":0}
    by_id={e["task"]["task_id"]:e for e in payload}
    task_by_id={e.task.task_id:e.task for e in entries}
    rows=con.execute("SELECT task_id,task_digest,task_json,state,candidate,candidate_digest,"
                     "review_digest,test_receipt,draft_receipt "
                     "FROM autonomous_candidate_jobs ORDER BY rowid").fetchall()
    state={}
    active={"queued","running","generated","reviewed","tested","review_required"}
    queued=[]
    for ident,receipt,raw,st,*evidence in rows:
        if ident not in by_id:
            if st in active:
                return {"state":"policy_blocked","calls":0}
            continue
        expected=dev.digest(dev.canonical(by_id[ident]["task"]))
        if receipt!=expected or not isinstance(raw,str) or dev.digest(raw)!=expected:
            return {"state":"policy_blocked","calls":0}
        if st=="completed" and not dev.completed_receipt_valid(*evidence):
            return {"state":"reconciliation_required","task_id":ident,"calls":0}
        state[ident]=st
        if st=="queued":
            queued.append(ident)
        elif st in active:
            return {"state":"reconciliation_required","task_id":ident,"calls":0}
    def ready(ident):
        return all(state.get(d)=="completed" for d in by_id[ident]["dependencies"])
    for ident,st in state.items():
        if st=="completed" and not ready(ident):
            return {"state":"reconciliation_required","task_id":ident,"calls":0}
    if queued:
        ident=queued[0]
        if not ready(ident):
            return {"state":"policy_blocked","calls":0}
    else:
        eligible=[i for i in by_id if i not in state and ready(i)]
        if not eligible:
            pending=sum(i not in state for i in by_id)
            return {"state":"waiting_dependencies" if pending else "idle","pending":pending,"calls":0}
        ident=min(eligible,key=lambda i:(by_id[i]["priority"],i))
        expected=dev.digest(dev.canonical(by_id[ident]["task"]))
        dev.enqueue(con,task_by_id[ident],approved_digest=expected)
    expected=dev.digest(dev.canonical(by_id[ident]["task"]))
    ancestors={}
    pending=list(by_id[ident]["dependencies"])
    while pending:
        predecessor=pending.pop()
        if predecessor not in ancestors:
            entry=by_id[predecessor]
            ancestors[predecessor]=dev.digest(dev.canonical(entry["task"]))
            pending.extend(entry["dependencies"])
    return dev.tick(con,model,sandbox_verify,publish_draft,enabled=True,
                    expected_task_digest=expected,required_predecessors=ancestors)

def snapshot(con, entries):
    """Counts only, no source, model responses, credentials or internal text."""
    p=catalog_payload(entries)
    states=dict(con.execute("SELECT task_id,state FROM autonomous_candidate_jobs"))
    counts={}
    for item in p:
        st=states.get(item["task"]["task_id"],"not_admitted")
        counts[st]=counts.get(st,0)+1
    return {"catalog_tasks":len(p),"states":counts}

def diagnose(con, entries, trusted_policy_digest):
    """Read-only, deterministic self-diagnosis of the reviewed candidate queue.

    Findings are bounded reason codes, not model-generated judgments or approvals.
    Completed rows are ledger claims, not proof of production operation.
    No external call, new task, retry, state change or policy relaxation occurs.
    """
    payload = catalog_payload(entries)
    if dev.digest(dev.canonical(payload)) != trusted_policy_digest:
        return {"schemaVersion":1,"scope":"candidate_queue","state":"blocked",
                "findings":[{"code":"policy_digest_mismatch","priority":0,"count":1,
                             "next":"review_pinned_catalog"}]}
    known = {e["task"]["task_id"]:e for e in payload}
    rows = con.execute("SELECT task_id,task_digest,task_json,state,candidate,candidate_digest,"
                       "review_digest,test_receipt,draft_receipt FROM autonomous_candidate_jobs").fetchall()
    states = {}
    counts = {}
    active = {"queued","running","generated","reviewed","tested","review_required"}
    uncertain = {"running","generated","reviewed","tested","review_required"}
    def record(code, priority, action):
        key = (priority,code,action)
        counts[key] = counts.get(key,0)+1
    for ident,stored,raw,st,code,h,review,test,draft in rows:
        if ident not in known:
            if st in active:
                record("foreign_active_task",0,"review_catalog_binding")
            continue
        expected = dev.digest(dev.canonical(known[ident]["task"]))
        if stored != expected or not isinstance(raw,str) or dev.digest(raw) != expected:
            record("task_integrity_mismatch",0,"review_task_integrity")
            continue
        states[ident] = st
        if st in uncertain:
            record("unresolved_effect",0,"independent_reconciliation")
        elif st == "blocked":
            record("candidate_blocked",1,"review_rejection_evidence")
        elif st == "completed":
            if not dev.completed_receipt_valid(code,h,review,test,draft):
                record("completion_receipt_inconsistent",0,"independent_receipt_review")
                states[ident] = "unverified_completion"
    ready = 0
    for ident,e in known.items():
        deps=e["dependencies"]
        if states.get(ident) in ("queued","completed") and any(states.get(d)!="completed" for d in deps):
            record("dependency_state_inconsistent",0,"review_dependency_ledger")
        if ident not in states:
            if all(states.get(d)=="completed" for d in deps):
                ready += 1
            elif any(states.get(d) in ("blocked","unverified_completion") for d in deps):
                record("blocked_dependency",1,"review_dependency_resolution")
            else:
                record("waiting_dependency",2,"observe_predecessor")
    findings=[{"code":code,"priority":priority,"count":count,"next":action}
              for (priority,code,action),count in sorted(counts.items())]
    return {"schemaVersion":1,"scope":"candidate_queue",
            "state":"blocked" if any(f["priority"]==0 for f in findings) else
                    "attention" if findings else "no_known_issue",
            "findings":findings,"readyUnadmitted":ready,
            "ledgerCompleted":sum(s=="completed" for s in states.values()),
            "productionVerified":False}
