"""Local association of canonical work with existing synthetic free-team templates.

Only operator-bound, scope-matched candidate work can be staged. This module
never calls a model, verifies price, reserves quota, or accepts a candidate
as a completed task. Only fixed synthetic TASKS text enters ai_work_orders.
"""
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3

from ai_team_dispatch import TASKS, ROUTE, _key
from autonomous_code_loop import _approved_tasks
from canonical_backlog_intake import canonical_tasks, _read, PACKAGE_FILE
from canonical_readiness_report import readiness
from development_approval_policy import task_digest

PURPOSE = "synthetic-candidate-only-v1"
PACKAGE_TEMPLATES = {
    "H300-001": (0,), "H300-006": (1,), "H300-011": (2,),
    "H300-016": (3,10), "H300-021": (5,), "H300-031": (3,),
    "H300-051": (4,), "H300-066": (4,), "H300-081": (9,),
    "H300-086": (12,), "H300-156": (6,), "H300-191": (11,),
    "H300-201": (8,), "H300-206": (7,), "H300-226": (9,11),
    "H300-236": (13,), "H300-266": (13,), "H300-276": (8,),
    "H300-291": (6,7),
}
ELIGIBLE_STAGES = frozenset(("contract","implementation","regression"))
REQUIRED_FIELDS = frozenset(("task_id","task_sha256","dispatch_sha256",
                             "provider","model","template_index","approved"))


def _valid_now(now):
    return type(now) in (int,float) and math.isfinite(now) and 0<=now<=10**12

def plan(catalog_dir, queue_db, dispatch_catalog, approvals, manifest, *, now):
    """Validate explicit local mapping; produce only fixed-template work descriptors."""
    if not _valid_now(now):
        raise ValueError("invalid_now")
    if (not isinstance(manifest, dict) or set(manifest) != {"purpose","entries"}
            or manifest["purpose"] != PURPOSE or not isinstance(manifest["entries"], list)
            or len(manifest["entries"]) > 32):
        raise ValueError("invalid_candidate_manifest")
    originals = canonical_tasks(catalog_dir)
    approved = {t["id"]: t for t in _approved_tasks(dispatch_catalog, approvals)}
    report = readiness(catalog_dir, queue_db, dispatch_catalog, approvals, now=now)
    packages = {row["id"]: p["package_id"]
                for p in _read(catalog_dir, PACKAGE_FILE)["packages"] for row in p["items"]}
    seen_tasks, seen_orders, result = set(), set(), []
    for row in manifest["entries"]:
        if not isinstance(row, dict) or set(row) != REQUIRED_FIELDS or row["approved"] is not True:
            raise ValueError("explicit_candidate_mapping_required")
        tid = row["task_id"]
        if not isinstance(tid, str) or tid not in originals or tid not in approved or tid in seen_tasks:
            raise ValueError("unknown_or_duplicate_task")
        task = originals[tid]
        if (row["task_sha256"] != task_digest(task)
                or row["dispatch_sha256"] != task_digest(approved[tid])):
            raise ValueError("candidate_scope_digest_mismatch")
        if report["task_reasons"][tid] not in ("ready_candidate","unadmitted_candidate"):
            raise ValueError("canonical_candidate_not_ready")
        stage = task["title"].rsplit(" / ",1)[-1]
        index = row["template_index"]
        if (stage not in ELIGIBLE_STAGES or type(index) is not int
                or index not in PACKAGE_TEMPLATES.get(packages.get(tid), ())):
            raise ValueError("unsupported_synthetic_mapping")
        provider, model = row["provider"],row["model"]
        if any(not isinstance(v,str) or not ROUTE.fullmatch(v) for v in (provider,model)):
            raise ValueError("invalid_candidate_route")
        template = TASKS[index]
        order_id = _key(provider,model,template)
        if order_id in seen_orders:
            raise ValueError("duplicate_synthetic_order")
        seen_tasks.add(tid)
        seen_orders.add(order_id)
        result.append({"task_id":tid,"task_sha256":row["task_sha256"],
                       "dispatch_sha256":row["dispatch_sha256"],"order_id":order_id,
                       "provider":provider,"model":model,"template_index":index})
    return result


def stage(con, catalog_dir, queue_db, dispatch_catalog, approvals, manifest, *, now):
    """Stage only fixed synthetic templates through the existing order table.

    Intended for explicit local operator use. The manifest is not a provider
    entitlement; the existing single quota-authority dispatcher still checks
    price, route and quota before any future call. No dispatch occurs here.
    Existing orders may be associated but never reset or replayed.
    """
    rows = plan(catalog_dir,queue_db,dispatch_catalog,approvals,manifest,now=now)
    inserted = bound = 0
    with con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("""CREATE TABLE IF NOT EXISTS canonical_team_links(
            task_id TEXT PRIMARY KEY, order_id TEXT NOT NULL UNIQUE,
            task_sha256 TEXT NOT NULL, dispatch_sha256 TEXT NOT NULL,
            linked_at INTEGER NOT NULL)""")
        for row in rows:
            tid,oid = row["task_id"],row["order_id"]
            existing = con.execute("""SELECT order_id,task_sha256,dispatch_sha256
                FROM canonical_team_links WHERE task_id=?""",(tid,)).fetchone()
            identity = (oid,row["task_sha256"],row["dispatch_sha256"])
            if existing is not None:
                if existing != identity:
                    raise ValueError("conflicting_candidate_mapping")
                continue
            if con.execute("SELECT 1 FROM canonical_team_links WHERE order_id=?",(oid,)).fetchone():
                raise ValueError("synthetic_order_already_linked")
            template = TASKS[row["template_index"]]
            existing_order = con.execute("""SELECT provider,model,task FROM ai_work_orders
                WHERE id=?""",(oid,)).fetchone()
            expected = (row["provider"],row["model"],template)
            if existing_order is not None and existing_order != expected:
                raise ValueError("existing_order_identity_mismatch")
            if existing_order is None:
                con.execute("""INSERT INTO ai_work_orders(id,provider,model,task,state)
                    VALUES(?,?,?,?,'pending')""",(oid,*expected))
                inserted += 1
            con.execute("INSERT INTO canonical_team_links VALUES(?,?,?,?,?)",
                        (tid,*identity,now))
            bound += 1
    return {"linked":bound,"new_synthetic_orders":inserted,
            "provider_calls":0,"canonical_completed":0}


def candidate_status(path):
    """Read the association and response digests, never return reply contents."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("existing_candidate_database_required")
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as con:
        con.execute("PRAGMA query_only=ON")
        rows = list(con.execute("""SELECT l.task_id,l.order_id,l.task_sha256,l.dispatch_sha256,
            o.provider,o.model,o.task,o.state,o.reply
            FROM canonical_team_links l LEFT JOIN ai_work_orders o ON o.id=l.order_id
            ORDER BY l.task_id"""))
    result = []
    for tid,oid,td,dd,provider,model,template,state,reply in rows:
        matched = (template in TASKS and isinstance(provider,str) and isinstance(model,str)
                   and _key(provider,model,template)==oid)
        digest = None
        if matched and state=="returned" and isinstance(reply,str) and 0<len(reply)<=200000 and reply.strip():
            try:
                digest=hashlib.sha256(reply.encode()).hexdigest()
            except UnicodeError:
                matched=False
        result.append({"task_id":tid,"order_id":oid,"task_sha256":td,"dispatch_sha256":dd,
                       "state":state if matched else "identity_mismatch",
                       "candidate_sha256":digest,
                       "canonical_completion_verified":False})
    return result
