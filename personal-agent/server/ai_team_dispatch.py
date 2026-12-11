"""Review-gated intake of AI-BUS work orders. No network or publication on import.

Invoke tick only inside the existing single quota-authority process, after
verifying zero-cost route entitlement. Responses are untrusted candidates,
not completed development tasks or independent review approvals.
"""
from collections import deque
import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path

TASKS = (
    "Implement dependency-aware queue refill.",
    "Implement deterministic task deduplication.",
    "Design atomic worker lease fencing.",
    "Write retry and recovery regression tests.",
    "Design independent code review receipts.",
    "Implement task dependency validation.",
    "Design model quota scheduling.",
    "Implement fail-closed cost policy.",
    "Design resource-aware parallel execution.",
    "Implement candidate integration validation.",
    "Design persistent workflow recovery.",
    "Write malformed model output tests.",
    "Design duplicate publication prevention.",
    "Implement evidence-backed task metrics.",
)
SYSTEM = ("You are a Python development specialist. Return concrete "
          "code, interfaces and synthetic tests. No network, private data, "
          "credentials, deployment or external side effects.")
ROUTE = re.compile(r"[A-Za-z0-9_./:@~+-]{1,160}\Z")
WAITING = ("pending", "waiting_quota", "waiting_free_verification")
OUTSTANDING = frozenset((*WAITING, "in_flight"))
TASK_RANK = {task: index for index, task in enumerate(TASKS)}
INTEGRATION_TASKS = tuple(TASKS[i] for i in (9, 3, 4, 12, 1, 2, 5, 10, 13))


def _focus_tasks(focus):
    if focus == "general":
        return TASKS
    if focus == "integration":
        return INTEGRATION_TASKS
    raise ValueError("invalid_dispatch_focus")

# Holds avoid wasting quota on failing exact routes. They never authorize calls.
HOLD_SECONDS = {"rate_limited": 300, "credits_required": 86400,
                "timeout": 120, "invalid_candidate": 120,
                "uncertain": 300, "reservation_uncertain": 300}


class FreeRouteFailure(Exception):
    """Typed failure from a trusted exact-route adapter, not model output."""
    def __init__(self, status):
        if type(status) is not int or status not in (402, 429):
            raise ValueError("invalid_route_failure")
        self.status = status
        super().__init__("free_route_failure")


def _clock(now):
    stamp = int(time.time()) if now is None else now
    if type(stamp) is not int or not 0 <= stamp <= 2**62:
        raise ValueError("invalid_dispatch_clock")
    return stamp


def _held(con, route, stamp):
    row = con.execute("SELECT until FROM ai_route_holds WHERE provider=? AND model=?",
                      route).fetchone()
    return row is not None and (type(row[0]) is not int or row[0] > stamp)


def _reason(exc):
    if isinstance(exc, FreeRouteFailure):
        return {402: "credits_required", 429: "rate_limited"}.get(exc.status, "uncertain")
    if isinstance(exc, TimeoutError):
        return "timeout"
    return "uncertain"



def _key(provider, model, task):
    return hashlib.sha256(json.dumps([provider, model, task],
        ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def connect(path):
    con = sqlite3.connect(path, timeout=10)
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("""CREATE TABLE IF NOT EXISTS ai_work_orders(
        id TEXT PRIMARY KEY, provider TEXT NOT NULL, model TEXT NOT NULL,
        task TEXT NOT NULL, state TEXT NOT NULL, reply TEXT,
        error TEXT, attempts INTEGER NOT NULL DEFAULT 0
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS ai_route_holds(
        provider TEXT NOT NULL, model TEXT NOT NULL, until INTEGER NOT NULL,
        reason TEXT NOT NULL, PRIMARY KEY(provider,model))""")
    con.execute("CREATE INDEX IF NOT EXISTS work_route_state_idx ON ai_work_orders(provider,model,state)")
    con.execute("CREATE INDEX IF NOT EXISTS work_task_idx ON ai_work_orders(task)")
    con.execute("CREATE INDEX IF NOT EXISTS work_pending_idx ON ai_work_orders(state,attempts,id)")
    con.commit()
    return con


def ingest(con, orders):
    """Only exact synthetic tasks are eligible. Unbound routes are reported."""
    if not isinstance(orders, list) or len(orders) > 500:
        raise ValueError("invalid_work_orders")
    admitted = unbound = rejected = 0
    with con:
        for row in orders:
            if not isinstance(row, dict):
                rejected += 1
                continue
            provider, model, task = (row.get(k) for k in ("provider", "model", "task"))
            if not model:
                unbound += 1
                continue
            if (not isinstance(provider, str) or not ROUTE.fullmatch(provider)
                    or not isinstance(model, str) or not ROUTE.fullmatch(model)
                    or task not in TASKS):
                rejected += 1
                continue
            cur = con.execute(
                "INSERT OR IGNORE INTO ai_work_orders(id,provider,model,task,state) "
                "VALUES(?,?,?,?, 'pending')", (_key(provider,model,task),provider,model,task))
            admitted += cur.rowcount
    return {"admitted": admitted, "unbound": unbound, "rejected": rejected}


def _routes(registered):
    if not isinstance(registered, dict) or len(registered) > 32:
        raise ValueError("invalid_registry")
    routes = []
    for provider, models in registered.items():
        if (not isinstance(provider, str) or not ROUTE.fullmatch(provider)
                or not isinstance(models, (list, tuple)) or len(models) > 32):
            raise ValueError("invalid_registry")
        for model in sorted(set(m for m in models if isinstance(m, str) and ROUTE.fullmatch(m))):
            routes.append((provider, model))
    if len(routes) > 128:
        raise ValueError("registry_route_limit")
    return sorted(routes)


def _route_candidates(con, provider, model, *, focus='general'):
    rows = list(con.execute("SELECT task,state FROM ai_work_orders WHERE provider=? AND model=?",
                            (provider, model)))
    return _candidates_from_rows(rows, _focus_tasks(focus))


def _candidates_from_rows(rows, eligible):
    # Park unrelated waiting work without cancelling or rewriting it.
    # Any in-flight order still fences the entire route.
    if any(state == "in_flight" or (task in eligible and state in OUTSTANDING)
           for task, state in rows):
        return []
    used = {task for task, _ in rows}
    return [task for task in eligible if task not in used]


def refill_registered(con, registered, verified_free, *, now=None, focus='general'):
    """Batch admission only; no provider activation, inference or quota debit.

    Avoid verifying routes with existing or exhausted work. Entitlement checks
    run outside the write transaction; dispatch independently checks again.
    """
    eligible = _focus_tasks(focus)
    rank = {task: i for i, task in enumerate(eligible)}
    verified = []
    routes = _routes(registered)
    # One consistent initial read replaces two queries per route. This is
    # advisory only: every route is checked again under BEGIN IMMEDIATE.
    grouped, holds = _route_inventory(con)
    for provider, model in routes:
        route = (provider, model)
        if route in holds and (type(holds[route]) is not int or holds[route] > _clock(now)):
            continue
        if not _candidates_from_rows(grouped.get(route, ()), eligible):
            continue
        try:
            if verified_free(provider, model) is True:
                verified.append((provider, model))
        except Exception:
            continue
    if not verified:
        return 0
    admitted = 0
    with con:
        con.execute("BEGIN IMMEDIATE")
        counts = dict(con.execute("SELECT task,COUNT(*) FROM ai_work_orders GROUP BY task"))
        for provider, model in verified:
            # Recheck inside the transaction after potentially slow verification.
            if _held(con, (provider, model), _clock(now)):
                continue
            candidates = _route_candidates(con, provider, model, focus=focus)
            if not candidates:
                continue
            task = min(candidates, key=lambda t: (counts.get(t, 0), rank[t]))
            cur = con.execute("INSERT OR IGNORE INTO ai_work_orders(id,provider,model,task,state) "
                              "VALUES(?,?,?,?,'pending')", (_key(provider,model,task),provider,model,task))
            if cur.rowcount:
                admitted += 1
                counts[task] = counts.get(task, 0) + 1
    return admitted


def _fair_rows(rows, dispatched):
    """Stable round-robin traversal proportional to waiting rows, not a dense grid."""
    groups = {}
    for row in rows:
        groups.setdefault(row[1], deque()).append(row)
    active = deque(groups[p] for p in sorted(groups, key=lambda p: (dispatched.get(p, 0), p)))
    while active:
        group = active.popleft()
        yield group.popleft()
        if group:
            active.append(group)


def _finish(con, ident, state, *, reply=None, error=None, hold=None, now=None):
    with con:
        cur = con.execute("UPDATE ai_work_orders SET state=?,reply=?,error=? "
                          "WHERE id=? AND state='in_flight'",
                          (state,reply,error,ident))
        if cur.rowcount == 1 and hold is not None:
            route, reason = hold
            con.execute("""INSERT INTO ai_route_holds(provider,model,until,reason)
                VALUES(?,?,?,?) ON CONFLICT(provider,model) DO UPDATE SET
                until=excluded.until, reason=excluded.reason
                WHERE excluded.until >= ai_route_holds.until""",
                (*route, _clock(now) + HOLD_SECONDS[reason], reason))
        return cur.rowcount == 1


def tick(con, *, registered, verified_free, reserve, call, max_calls=1, now=None, focus='general'):
    """Reserve before calling. Both price and quota must be independently valid.

    registered: current provider -> list of models from the existing free pool.
    verified_free: trusted callable(provider, model) -> True only for a route
      whose current zero-price and account entitlement have been checked.
    reserve: existing atomic/single-authority quota reservation callback.
    call: existing free-only exact-route callback(provider, model, system, task).
    No fallback, no automatic replay of uncertain/in-flight requests.
    """
    if type(max_calls) is not int or not 1 <= max_calls <= 4:
        raise ValueError("invalid_call_limit")
    _clock(now)
    eligible = _focus_tasks(focus)
    placeholders = ",".join("?" for _ in eligible)
    rows = list(con.execute("SELECT id,provider,model,task FROM ai_work_orders "
                            "WHERE state IN ('pending','waiting_quota','waiting_free_verification') "
                            "AND task IN (" + placeholders + ") ORDER BY attempts,id", eligible))
    # Prefer under-served providers, then round-robin across their queues.
    dispatched = dict(con.execute("SELECT provider,SUM(attempts) FROM ai_work_orders GROUP BY provider"))
    attempted = returned = 0
    denied_routes, unverified_routes = set(), set()
    metrics = {"considered": 0, "verification_blocked": 0, "quota_denied": 0,
               "busy_route": 0, "reservation_uncertain": 0, "held_route": 0}
    for ident, provider, model, task in _fair_rows(rows, dispatched):
        if attempted >= max_calls:
            break
        metrics["considered"] += 1
        route = (provider, model)
        if _held(con, route, _clock(now)):
            metrics["held_route"] += 1
            continue
        if route in denied_routes:
            continue
        if route in unverified_routes:
            verified = False
        else:
            try:
                verified = model in registered.get(provider, ()) and verified_free(provider,model) is True
            except Exception:
                verified = False
        if not verified:
            unverified_routes.add(route)
            metrics["verification_blocked"] += 1
            with con:
                con.execute("UPDATE ai_work_orders SET state='waiting_free_verification' "
                            "WHERE id=? AND state IN ('pending','waiting_quota','waiting_free_verification')",
                            (ident,))
            continue
        with con:
            con.execute("BEGIN IMMEDIATE")
            if _held(con, route, _clock(now)):
                metrics["held_route"] += 1
                continue
            # A crash can leave a route's prior request unresolved. Do not
            # issue another order on that route until the host reconciles it.
            busy = con.execute("SELECT 1 FROM ai_work_orders WHERE provider=? AND model=? "
                               "AND state='in_flight' LIMIT 1", route).fetchone()
            if busy:
                metrics["busy_route"] += 1
                continue
            cur = con.execute("UPDATE ai_work_orders SET state='in_flight' "
                              "WHERE id=? AND state IN ('pending','waiting_quota','waiting_free_verification')",
                              (ident,))
            claimed = cur.rowcount == 1
        if not claimed:
            continue
        try:
            allowed = reserve(provider, model)
        except Exception as exc:
            _finish(con,ident,"failed_uncertain",error=type(exc).__name__,
                    hold=(route,"reservation_uncertain"),now=now)
            metrics["reservation_uncertain"] += 1
            denied_routes.add(route)
            continue
        if allowed is not True:
            _finish(con,ident,"waiting_quota")
            metrics["quota_denied"] += 1
            denied_routes.add(route)
            continue
        with con:
            con.execute("UPDATE ai_work_orders SET attempts=attempts+1 WHERE id=?", (ident,))
        attempted += 1
        try:
            reply = call(provider, model, SYSTEM, task)
        except Exception as exc:
            _finish(con,ident,"failed_uncertain",error=type(exc).__name__,
                    hold=(route,_reason(exc)),now=now)
            continue
        if not isinstance(reply,str) or not reply.strip() or len(reply)>200_000:
            _finish(con,ident,"failed_uncertain",error="invalid_candidate",
                    hold=(route,"invalid_candidate"),now=now)
            continue
        if _finish(con,ident,"returned",reply=reply):
            returned += 1
    return {"attempted":attempted,"returned":returned,"states":status(con),
            "dispatch_diagnostics":metrics, "focus":focus,
            "active_route_holds":dict(con.execute(
                "SELECT reason,COUNT(*) FROM ai_route_holds WHERE until>? GROUP BY reason",
                (_clock(now),)))}


def capacity_snapshot(con, registered, *, focus="general", now=None):
    """Read-only local scheduling inventory; not entitlement, quota or liveness.

    Classify every registered route exactly once using one SQL snapshot.
    No callbacks, external requests, state changes or model output disclosure.
    """
    stamp = _clock(now)
    eligible = set(_focus_tasks(focus))
    routes = _routes(registered)
    grouped, holds = _route_inventory(con)
    counts = {key: 0 for key in ("in_flight", "held", "waiting",
                                 "refill_candidate", "catalog_exhausted")}
    waiting_orders = parked_orders = 0
    for route in routes:
        orders = grouped.get(route, ())
        waiting_orders += sum(task in eligible and state in WAITING
                              for task, state in orders)
        parked_orders += sum(task not in eligible and state in WAITING
                             for task, state in orders)
        if any(state == "in_flight" for _, state in orders):
            key = "in_flight"
        elif route in holds and (type(holds[route]) is not int or holds[route] > stamp):
            key = "held"
        elif any(task in eligible and state in WAITING for task, state in orders):
            key = "waiting"
        elif eligible - {task for task, _ in orders}:
            key = "refill_candidate"
        else:
            key = "catalog_exhausted"
        counts[key] += 1
    return {"registered_routes": len(routes), "route_counts": counts,
            "waiting_orders": waiting_orders, "parked_orders": parked_orders,
            "focus": focus, "observed_at": stamp,
            "entitlement_verified": False, "quota_verified": False,
            "worker_liveness_verified": False}


def _route_inventory(con):
    rows = con.execute("""
        SELECT o.provider,o.model,o.task,o.state,h.until
        FROM ai_work_orders o LEFT JOIN ai_route_holds h
        ON o.provider=h.provider AND o.model=h.model
        UNION ALL
        SELECT h.provider,h.model,NULL,NULL,h.until FROM ai_route_holds h
        WHERE NOT EXISTS (SELECT 1 FROM ai_work_orders o
                          WHERE o.provider=h.provider AND o.model=h.model)
    """).fetchall()
    grouped, holds = {}, {}
    for provider, model, task, state, until in rows:
        route = (provider, model)
        if task is not None:
            grouped.setdefault(route, []).append((task, state))
        if until is not None:
            holds[route] = until
    return grouped, holds


def status(con):
    return dict(con.execute("SELECT state,COUNT(*) FROM ai_work_orders GROUP BY state"))


def collab_tick(con, worker, calls, verified_free, *, max_calls=1, refill=False, focus='general'):
    """Adapter for the existing collab worker's single quota-authority loop.

    Must not be invoked by a second process alongside that loop until the
    existing quota reservation is proven cross-process atomic.
    The caller supplies its existing CallLog and verified free entitlement.
    reserve_free_quota must persist the debit or refuse. The legacy
    free_quota_allow method is not a durability guarantee and is not used.
    """
    _focus_tasks(focus)
    if type(max_calls) is not int or not 1 <= max_calls <= 4:
        raise ValueError("invalid_call_limit")
    registered = worker.free_pools()
    reserve_durable = getattr(worker, "reserve_free_quota", None)
    added = (refill_registered(con, registered, verified_free, focus=focus)
             if refill is True and callable(reserve_durable) else 0)
    result = tick(con, registered=registered, verified_free=verified_free,
                reserve=lambda provider, model:
                    reserve_durable(provider) if callable(reserve_durable) else False,
                call=lambda provider, model, system, task:
                    calls.ask_free_once(provider,system,task,model=model),
                max_calls=max_calls, focus=focus)
    if refill is True:
        result["refilled"] = added
    return result


def load_orders(path):
    path = Path(path)
    if path.stat().st_size > 500_000:
        raise ValueError("work_order_file_too_large")
    return json.loads(path.read_text(encoding="utf-8"))
