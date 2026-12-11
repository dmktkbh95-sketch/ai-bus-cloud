"""Review-gated intake of AI-BUS work orders. No network or publication on import.

Invoke tick only inside the existing single quota-authority process, after
verifying zero-cost route entitlement. Responses are untrusted candidates,
not completed development tasks or independent review approvals.
"""
import hashlib
import json
import re
import sqlite3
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


def refill_registered(con, registered, verified_free):
    """Assign one distinct synthetic task to each idle verified route.

    The caller is the existing single quota authority; no provider is enabled
    by this function. Exact route/task keys prevent duplicate work after restart.
    """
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
    admitted = 0
    for provider, model in sorted(routes):
        try:
            entitled = verified_free(provider, model) is True
        except Exception:
            entitled = False
        if not entitled:
            continue
        with con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT 1 FROM ai_work_orders WHERE provider=? AND model=? "
                           "AND state IN ('pending','waiting_quota','waiting_free_verification','in_flight')",
                           (provider, model)).fetchone():
                continue
            used = {r[0] for r in con.execute(
                "SELECT task FROM ai_work_orders WHERE provider=? AND model=?", (provider, model))}
            counts = dict(con.execute("SELECT task,COUNT(*) FROM ai_work_orders GROUP BY task"))
            candidates = [task for task in TASKS if task not in used]
            if not candidates:
                continue
            task = min(candidates, key=lambda t: (counts.get(t, 0), TASKS.index(t)))
            cur = con.execute("INSERT OR IGNORE INTO ai_work_orders(id,provider,model,task,state) "
                              "VALUES(?,?,?,?,'pending')", (_key(provider,model,task),provider,model,task))
            admitted += cur.rowcount
    return admitted


def _finish(con, ident, state, *, reply=None, error=None):
    with con:
        con.execute("UPDATE ai_work_orders SET state=?,reply=?,error=? "
                    "WHERE id=? AND state='in_flight'",
                    (state,reply,error,ident))


def tick(con, *, registered, verified_free, reserve, call, max_calls=1):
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
    rows = list(con.execute("SELECT id,provider,model,task FROM ai_work_orders "
                            "WHERE state IN ('pending','waiting_quota','waiting_free_verification') "
                            "ORDER BY attempts,id"))
    # Prefer under-served providers, then round-robin across provider queues.
    # A large queue for one provider must not starve other verified routes.
    dispatched = dict(con.execute("SELECT provider,SUM(attempts) FROM ai_work_orders GROUP BY provider"))
    by_provider = {}
    for row in rows:
        by_provider.setdefault(row[1], []).append(row)
    order = sorted(by_provider, key=lambda p: (dispatched.get(p, 0), p))
    rows = [by_provider[p][i] for i in range(max(map(len, by_provider.values()), default=0))
            for p in order if i < len(by_provider[p])]
    attempted = returned = 0
    for ident, provider, model, task in rows:
        if attempted >= max_calls:
            break
        try:
            verified = model in registered.get(provider, ()) and verified_free(provider,model) is True
        except Exception:
            verified = False
        if not verified:
            with con:
                con.execute("UPDATE ai_work_orders SET state='waiting_free_verification' "
                            "WHERE id=? AND state IN ('pending','waiting_quota','waiting_free_verification')",
                            (ident,))
            continue
        with con:
            cur = con.execute("UPDATE ai_work_orders SET state='in_flight' "
                              "WHERE id=? AND state IN ('pending','waiting_quota','waiting_free_verification')",
                              (ident,))
            claimed = cur.rowcount == 1
        if not claimed:
            continue
        try:
            allowed = reserve(provider, model)
        except Exception as exc:
            _finish(con,ident,"failed_uncertain",error=type(exc).__name__)
            continue
        if allowed is not True:
            _finish(con,ident,"waiting_quota")
            continue
        with con:
            con.execute("UPDATE ai_work_orders SET attempts=attempts+1 WHERE id=?", (ident,))
        attempted += 1
        try:
            reply = call(provider, model, SYSTEM, task)
            if not isinstance(reply,str) or not reply.strip() or len(reply)>200_000:
                raise ValueError("invalid_candidate")
        except Exception as exc:
            _finish(con,ident,"failed_uncertain",error=type(exc).__name__)
            continue
        _finish(con,ident,"returned",reply=reply)
        returned += 1
    return {"attempted":attempted,"returned":returned,"states":status(con)}


def status(con):
    return dict(con.execute("SELECT state,COUNT(*) FROM ai_work_orders GROUP BY state"))


def collab_tick(con, worker, calls, verified_free, *, max_calls=1, refill=False):
    """Adapter for the existing collab worker's single quota-authority loop.

    Must not be invoked by a second process alongside that loop until the
    existing quota reservation is proven cross-process atomic.
    The caller supplies its existing CallLog and verified free entitlement.
    reserve_free_quota must persist the debit or refuse. The legacy
    free_quota_allow method is not a durability guarantee and is not used.
    """
    registered = worker.free_pools()
    reserve_durable = getattr(worker, "reserve_free_quota", None)
    added = refill_registered(con, registered, verified_free) if refill is True else 0
    result = tick(con, registered=registered, verified_free=verified_free,
                reserve=lambda provider, model:
                    reserve_durable(provider) if callable(reserve_durable) else False,
                call=lambda provider, model, system, task:
                    calls.ask_free_once(provider,system,task,model=model),
                max_calls=max_calls)
    if refill is True:
        result["refilled"] = added
    return result


def load_orders(path):
    path = Path(path)
    if path.stat().st_size > 500_000:
        raise ValueError("work_order_file_too_large")
    return json.loads(path.read_text(encoding="utf-8"))
