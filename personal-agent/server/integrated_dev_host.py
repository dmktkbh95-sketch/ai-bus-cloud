"""Cycle 15: narrow integration of the existing candidate coordinator and provider runtime.

No new listening service, external tool execution, operational approvals or production
writes. The authenticated host calls run_once from its existing isolated worker.
Quota reservation, sandbox and draft publisher are independently trusted host adapters.
No automatic fallback, no synthetic success, no replay of uncertain model calls.
"""
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from dataclasses import dataclass
import autonomous_dev as dev
import autonomous_coordinator as coordinator
from chain_runtime_guard import EffectLedger

@dataclass(frozen=True)
class Route:
    provider: str
    model: str

def _digest(obj):
    return dev.digest(dev.canonical(obj))

def _state_path(root, name):
    p=Path(root)
    if not p.is_absolute() or p.resolve(strict=True)!=p:
        raise PermissionError("canonical_private_state_required")
    info=p.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077:
        raise PermissionError("private_state_required")
    q=p/name
    if q.is_symlink():raise PermissionError("unsafe_state_file")
    if q.exists():
        info=q.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1:
            raise PermissionError("unsafe_state_file")
    else:
        fd=os.open(q,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        os.close(fd)
    return q

class IntegratedDevHost:
    def __init__(self, root, entries, pinned_digest, routes, *,
                 quota_reserve, sandbox_verify, publish_draft, provider_module=None):
        if coordinator.policy_digest(entries)!=pinned_digest:
            raise PermissionError("catalog_digest_mismatch")
        if not isinstance(routes,dict):
            raise ValueError("invalid_routes")
        needed={p for e in entries for p in (e.task.author,e.task.reviewer)}
        if set(routes)!=needed:
            raise ValueError("explicit_routes_required")
        for name,route in routes.items():
            if not isinstance(route,Route) or route.provider!=name or not isinstance(route.model,str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}",route.model):
                raise ValueError("invalid_route")
        if any(not callable(x) for x in (quota_reserve,sandbox_verify,publish_draft)):
            raise ValueError("trusted_host_adapters_required")
        if provider_module is None:
            import providers as provider_module
        self.root=Path(root)
        self.entries=tuple(entries)
        self.pin=pinned_digest
        self.routes=dict(routes)
        self.quota_reserve=quota_reserve
        self.sandbox_verify=sandbox_verify
        self.publish_draft=publish_draft
        self.providers=provider_module

    def _open_jobs(self):
        con=sqlite3.connect(_state_path(self.root,"candidate-jobs.db"),timeout=5)
        tables={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables-{"autonomous_candidate_jobs"}:
            con.close()
            raise PermissionError("dedicated_job_database_required")
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=FULL")
        dev.init(con)
        return con

    def _invoke(self,con,ledger,name,messages):
        route=self.routes.get(name)
        if route is None:
            raise PermissionError("route_not_pinned")
        # The caller is the coordinator, never an HTTP payload.
        rows=con.execute("SELECT task_id,state,task_json FROM autonomous_candidate_jobs WHERE state IN ('running','generated')").fetchall()
        if len(rows)!=1:
            raise PermissionError("single_active_task_required")
        ident,stage,task_json=rows[0]
        task=json.loads(task_json)
        role="author" if stage=="running" else "reviewer"
        if task[role]!=name:
            raise PermissionError("role_mismatch")
        if not isinstance(messages,list) or len(messages)!=2 or messages[0].get("role")!="system" or messages[1].get("role")!="user" or any(set(m)!={"role","content"} or not isinstance(m["content"],str) for m in messages):
            raise ValueError("invalid_model_messages")
        if len(dev.canonical(messages).encode())>65536:
            raise ValueError("model_input_too_large")
        payload={"provider":name,"model":route.model,"messages":messages}
        request_digest=_digest(payload)
        key="model:"+ident+":"+role
        token=ledger.reserve(key,request_digest)
        if token is None:
            raise PermissionError("model_call_already_reserved")
        try:
            # Host must atomically reserve a verified free allocation for this exact request,
            # including local resource limits. Unknown free eligibility MUST return False.
            if self.quota_reserve(name,route.model,request_digest) is not True:
                raise PermissionError("quota_not_confirmed")
            # Existing HARU provider contract: explicit provider and model, no auto fallback.
            if tuple(self.providers.choose(name,route.model))!=(name,route.model):
                raise PermissionError("provider_selection_mismatch")
            context={"system":messages[0]["content"],"messages":[messages[1]],"memories":[]}
            result=self.providers.chat(context,provider=name,model=route.model)
            if not isinstance(result,dict) or result.get("provider")!=name or result.get("model")!=route.model:
                raise ValueError("provider_response_mismatch")
            # This module accepts only the existing providers' actual response contract.
            external=name!="ollama"
            if result.get("external") is not external:
                raise ValueError("provider_boundary_mismatch")
            reply=dev.bounded(result.get("reply"),16000)
            receipt=_digest({"request":request_digest,"reply_digest":dev.digest(reply),"provider":name,"model":route.model})
            if not ledger.finish(key,token,state="COMMITTED",receipt=receipt):
                raise RuntimeError("model_receipt_not_committed")
            return reply
        except Exception:
            ledger.finish(key,token,state="UNVERIFIED")
            raise

    def run_once(self,*,enabled=False):
        if enabled is not True:
            return {"state":"disabled","calls":0}
        return self._with_tick_lock(self._run_locked_tick)

    def run_batch(self, *, enabled=False, max_cycles=4):
        """Advance pinned independent or dependent candidates without a new user prompt.

        Keep the existing exclusive host lock for the entire bounded batch. Every
        candidate still passes the same immutable catalog, quota, independent
        review, fixed tests, draft-only publisher and uncertain-effect ledger.
        An idle/blocked policy or unknown side effect ends the batch; no replay.
        This method is a host scheduler entry point, not a new permission or daemon.
        ``calls`` counts attempted model stages, not verified network requests.
        """
        if enabled is not True:
            return {"state":"disabled","calls":0}
        if type(max_cycles) is not int or not 1 <= max_cycles <= 16:
            raise ValueError("invalid_batch_cycle_limit")

        def advance_batch():
            report={"state":"batch_finished","calls":0,"cycles":0,"completed":0,
                    "review_rejected":0,"stop_reason":"cycle_limit"}
            for _ in range(max_cycles):
                result=self._run_locked_tick()
                report["cycles"]+=1
                state=result.get("state") if type(result) is dict else None
                calls=result.get("calls") if type(result) is dict else None
                if type(calls) is not int or not 0<=calls<=2 or type(state) is not str:
                    report["stop_reason"]="unknown_outcome"
                    break
                report["calls"]+=calls
                diagnosis=result.get("diagnosis")
                findings=diagnosis.get("findings") if type(diagnosis) is dict else None
                verified_diagnosis=(type(diagnosis) is dict and diagnosis.get("state") in ("attention","no_known_issue")
                    and type(findings) is list and all(type(f) is dict and type(f.get("priority")) is int and f["priority"]>0 for f in findings))
                if state=="completed" and calls==2:
                    report["completed"]+=1
                    if not verified_diagnosis:
                        report["stop_reason"]="diagnostic_blocked"
                        break
                    continue
                if state=="blocked" and calls==2 and verified_diagnosis and any(f.get("code")=="candidate_blocked" for f in findings):
                    # The coordinator already durably rejected this candidate;
                    # only unrelated eligible work may now be selected.
                    report["review_rejected"]+=1
                    continue
                report["stop_reason"]=state if state in ("idle","waiting_dependencies","policy_blocked","reconciliation_required","review_required","blocked") else "unknown_outcome"
                break
            return report
        return self._with_tick_lock(advance_batch)

    def _with_tick_lock(self, operation):
        # One process owns the full candidate tick, including provider and
        # draft effects. Never remove the lock file; inode identity matters.
        # Kernel releases the lock on process exit. Uncertain ledger effects
        # still require independent reconciliation on the next tick.
        try:
            lock_path=_state_path(self.root,"candidate-tick.lock")
        except FileExistsError:
            # Another process won the initial exclusive creation race.
            lock_path=_state_path(self.root,"candidate-tick.lock")
        fd=os.open(lock_path,os.O_RDWR|os.O_NOFOLLOW)
        try:
            info=os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid()
                    or info.st_mode&0o077 or info.st_nlink!=1):
                raise PermissionError("unsafe_tick_lock")
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                return {"state":"worker_busy","calls":0}
            return operation()
        finally:
            os.close(fd)

    def _run_locked_tick(self):
        con=self._open_jobs()
        ledger=None
        try:
            ledger=EffectLedger(_state_path(self.root,"candidate-effects.db"))
            diagnosis=coordinator.diagnose(con,self.entries,self.pin)
            if any(f["code"] in ("completion_receipt_inconsistent","dependency_state_inconsistent")
                   for f in diagnosis["findings"]):
                return {"state":"policy_blocked","calls":0,"diagnosis":diagnosis}
            result=coordinator.advance(con,self.entries,self.pin,
                lambda name,messages:self._invoke(con,ledger,name,messages),
                self.sandbox_verify,self.publish_draft,enabled=True)
            # A diagnostic failure must never turn a completed effect into a retry.
            try:
                result["diagnosis"]=coordinator.diagnose(con,self.entries,self.pin)
            except (sqlite3.Error,ValueError):
                result["diagnosis"]={"schemaVersion":1,"scope":"candidate_queue",
                    "state":"unknown","findings":[{"code":"diagnostic_unavailable",
                    "priority":0,"count":1,"next":"inspect_private_ledger"}]}
            return result
        finally:
            if ledger is not None:ledger.close()
            con.close()

    def status(self):
        # Counts only. No prompt, response, key, source code or raw exception is returned.
        con=self._open_jobs()
        try:
            out=coordinator.snapshot(con,self.entries)
            return {"schemaVersion":1,"observedAt":time.time(),"scope":"candidate_dev",
                    "catalogTasks":out["catalog_tasks"],"states":out["states"],
                    "diagnosis":coordinator.diagnose(con,self.entries,self.pin)}
        finally:con.close()

def authorized_status(host, authorization, token):
    """Read-only status hook for an already protected local host route.
    Configure the real transport separately; this module does not open a port.
    """
    if not isinstance(token,str) or len(token)<32 or not token.isascii():
        return 503,{"error":"status_auth_not_configured"}
    if not isinstance(authorization,str) or not authorization.isascii() or not hmac.compare_digest(authorization,"Bearer "+token):
        return 401,{"error":"unauthorized"}
    return 200,host.status()
