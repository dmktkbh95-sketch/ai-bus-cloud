"""Read-only queue admission diagnostics, never claim or authorize work."""
from contextlib import closing
from collections import Counter
import json
import sqlite3
from pathlib import Path

from autonomous_code_loop import _approved_tasks
from durable_task_queue import _path_key, _dependencies, _reviewed_completed_ids, _valid_path, MAX_PRIORITY, PRIORITY_AGING_SECONDS


def _paths_conflict(left, right):
    return any(a == b or a.startswith(b + "/") or b.startswith(a + "/")
               for a in left for b in right)


def _parallel_plan(ordered, scopes, occupied, *, capacity):
    """Conservative priority-preserving advice, never a claim or dispatch."""
    chosen, used = [], set(occupied)
    blocked = Counter()
    for tid in ordered:
        scope = scopes.get(tid)
        if not scope:
            blocked["invalid_path_scope"] += 1
        elif _paths_conflict(scope, used):
            blocked["parallel_path_conflict"] += 1
        elif len(chosen) >= capacity:
            blocked["parallel_capacity"] += 1
        else:
            chosen.append(tid)
            used.update(scope)
    return chosen, dict(blocked)


def explain_queue(db_path, catalog_path, approval_path, *, now, slots=1):
    """Explain known admission barriers in the Mac unrelated-review lane.

    A snapshot is not a lease, liveness proof or dispatch permission.
    Never change the DB or bypass a blocking unknown-effect receipt.
    """
    if type(now) is not int or now < 0 or type(slots) is not int or not 1 <= slots <= 4:
        raise ValueError("invalid_observation_parameters")
    tasks = _approved_tasks(catalog_path, approval_path)
    approved = {t["id"]: json.dumps(t, sort_keys=True, ensure_ascii=False) for t in tasks}
    if len(approved) != len(tasks):
        raise ValueError("duplicate_approved_id")
    path = Path(db_path).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows = list(db.execute(
            "SELECT id,state,payload,paths,attempts,retry_after,expires,"
            "receipt,publication_ref,base_priority,ready_since FROM tasks ORDER BY rowid"))
        # Match the current queue's reviewed prerequisite rule in the same
        # read transaction. A raw completed state alone is not enough.
        completed = _reviewed_completed_ids(db)
    eligible_scope = {t["id"] for t in tasks if _dependencies(t).issubset(completed)}
    # Match DurableQueue.admit serialization without changing approval identity.
    approved_paths = {t["id"]: sorted(set(t["paths"])) for t in tasks}
    existing = {r[0] for r in rows}
    missing = [t["id"] for t in tasks if t["id"] not in existing
               and t["id"] in eligible_scope]
    blocked_deps = [t["id"] for t in tasks if t["id"] not in existing
                    and t["id"] not in eligible_scope]
    active = [r for r in rows if r[1] == "leased"]
    expired = any(r[6] is None or r[6] <= now for r in active)
    unknown = any(r[1] == "review_required" and r[7] is None and r[8] is None for r in rows)
    reserved = [r for r in rows if r[1] in ("leased", "awaiting_review", "review_required")]
    delayed = [r for r in rows if r[1] == "ready" and r[4] > 0 and r[5] > now
               and r[0] in eligible_scope and approved.get(r[0]) == r[2]]
    def validated_scope(value):
        if type(value) is not list or not value or any(
                type(p) is not str or not _valid_path(p) for p in value):
            return None
        return frozenset(value)

    def stored_scope(r):
        try:
            return validated_scope(json.loads(r[3]))
        except (TypeError, ValueError, RecursionError):
            return None

    def paths(r):
        return {_path_key(p) for p in (stored_scope(r) or ())}
    reserved_paths = [paths(r) for r in reserved + delayed]
    occupied = set().union(*reserved_paths)
    empty_reservation = any(not p for p in reserved_paths)
    reasons = Counter()
    eligible = []
    scopes = {}

    def priority(row):
        since = row[10] if row[10] is not None else now
        return min(MAX_PRIORITY, row[9] + int(max(0, now - since) / PRIORITY_AGING_SECONDS))

    for row in sorted(rows, key=priority, reverse=True):
        tid, state, payload, _, _, retry_after, *_ = row
        if state != "ready":
            continue
        if approved.get(tid) != payload:
            reasons["scope_missing_or_changed"] += 1
        elif tid not in eligible_scope:
            reasons["dependency_review_missing"] += 1
        elif retry_after > now:
            reasons["retry_not_due"] += 1
        elif expired or unknown:
            reasons["reconciliation_required"] += 1
        elif len(active) >= slots:
            reasons["author_capacity"] += 1
        else:
            raw_paths = stored_scope(row)
            expected = validated_scope(approved_paths.get(tid))
            if raw_paths is None or raw_paths != expected:
                reasons["invalid_path_scope"] += 1
                continue
            scope = {_path_key(p) for p in raw_paths}
            if reserved_paths and (empty_reservation or _paths_conflict(occupied, scope)):
                reasons["path_reserved"] += 1
                continue
            scopes[tid] = scope
            eligible.append(tid)
    # Report the same bounded aging order as claim; ties preserve rowid.
    generic_precedes_ux = bool(eligible and eligible[0].startswith("H300-")
                               and any(t.startswith("UX-") for t in eligible[1:]))
    capacity = max(0, slots - len(active))
    wave, wave_blocked = _parallel_plan(eligible, scopes, occupied, capacity=capacity)
    # Preserve the existing parallel diagnostic used by downstream summaries.
    if reasons["invalid_path_scope"]:
        wave_blocked["invalid_path_scope"] = reasons["invalid_path_scope"]
    return {
        "eligible_ready_ids": eligible,
        "parallel_wave_ids": wave,
        "parallel_wave_block_reasons": wave_blocked,
        "parallel_wave_capacity": capacity,
        "parallel_wave_advisory_only": True,
        "unadmitted_dependency_ready_ids": missing,
        "unadmitted_dependency_blocked_ids": blocked_deps,
        "ready_block_reasons": dict(reasons),
        "active_author_leases": len(active),
        "unknown_effect_reconciliation": expired or unknown,
        "generic_precedes_user_workflow": generic_precedes_ux,
        "queue_order": "bounded_priority_aging",
        "task_age_available": bool(eligible) and all(r[10] is not None and r[10] <= now
                                                   for r in rows if r[0] in eligible),
        "dispatch_authorized": False,
    }
