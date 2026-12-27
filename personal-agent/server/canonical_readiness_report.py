"""Read-only readiness diagnostics for the exact original HARU backlog.

Never modifies approval manifests, claims leases or treats a report as approval.
Local task definitions and receipt contents are not included in the output.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from autonomous_code_loop import _approved_tasks
from backlog_progress_snapshot import _read_json, _record_matches
from canonical_backlog_intake import canonical_tasks, FIELDS, PACKAGE_FILE, _read
from development_approval_policy import PROTECTED_FILENAMES
from durable_task_queue import (
    _dependencies, _path_key, _paths_conflict, _reservation_keys,
    _reviewed_completed_ids, _stored_path_keys,
)


# Failure text can include private exception details. Export fixed codes only.
_FAILURE_CODES = frozenset({
    "isolated_tests_failed", "model_output_rejected", "isolated_model_python_invalid",
    "local_model_generated_no_changes", "cancelled_by_operator",
})


def _original_matches(task, original):
    return (all(task.get(key) == original[key] for key in FIELDS if key != "text")
            and isinstance(task.get("text"), str)
            and (task["text"] == original["text"] or
                 task["text"].startswith(original["text"] + "\nImplementation constraints: ")))


def _hourly_evidence(stamps, now):
    """24 rolling one-hour buckets of currently matched evidence, not audit history."""
    start = now - 24 * 3600
    bins = [0] * 24
    before = 0
    for stamp in stamps:
        if type(stamp) is not int or not 0 <= stamp <= now:
            raise ValueError("invalid_evidence_time")
        if stamp <= start:
            before += 1
        else:
            bins[(stamp - start - 1) // 3600] += 1
    cumulative = before
    hours = []
    for index, count in enumerate(bins):
        cumulative += count
        hours.append({"end_inclusive": start + (index + 1) * 3600,
                      "recorded": count, "cumulative": cumulative})
    return {"window_start_exclusive": start, "window_end_inclusive": now,
            "before_window": before, "last_24h": sum(bins), "hours": hours,
            "basis": "current_matched_review_chain_not_historical_audit"}


def _dependency_frontier(originals, accepted, reasons):
    """Attribute unfinished canonical tasks to distinct unresolved root prerequisites.

    This is an evidence-chain diagnostic, not an estimate of dispatchability.
    Counts include unscoped dependents; resolving a root alone does not
    guarantee they can run. Only canonical identifiers and fixed reason codes
    are included.
    """
    missing = {
        ident: sorted(set(task["depends_on"]) - accepted)
        for ident, task in originals.items() if ident not in accepted
    }
    memo = {}

    def roots(ident):
        if ident not in memo:
            parents = missing[ident]
            memo[ident] = (set().union(*(roots(parent) for parent in parents))
                           if parents else {ident})
        return memo[ident]

    impact = Counter()
    direct = {ident: parents for ident, parents in missing.items() if parents}
    for ident in direct:
        impact.update(roots(ident))
    return {
        "missing_direct": direct,
        "roots": [{"task_id": ident, "dependent_count": count, "reason": reasons[ident]}
                  for ident, count in sorted(impact.items(), key=lambda pair: (-pair[1], pair[0]))],
        "basis": "current_canonical_review_chain_not_dispatch_permission",
    }


def readiness(catalog_dir, db_path, dispatch_catalog, approvals, *, now):
    if type(now) is not int or now < 0:
        raise ValueError("invalid_observation_time")
    originals = canonical_tasks(catalog_dir)
    packages = _read(catalog_dir, PACKAGE_FILE)["packages"]
    mapping = {}
    for package in packages:
        for item in package["items"]:
            ident = item["id"]
            if ident in mapping or ident not in originals or any(
                    item.get(key) != originals[ident][key] for key in FIELDS):
                raise ValueError("package_mapping_changed")
            mapping[ident] = package["package_id"]
    if set(mapping) != set(originals):
        raise ValueError("package_coverage_changed")
    approved = {}
    for task in _approved_tasks(dispatch_catalog, approvals):
        ident = task["id"]
        if ident in approved:
            raise ValueError("duplicate_scope")
        approved[ident] = task
    payloads = {tid: json.dumps(task, sort_keys=True, ensure_ascii=False)
                for tid, task in approved.items()}
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("existing_queue_database_required")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        marks = ",".join("?" for _ in originals)
        rows = {row[0]: row[1:] for row in db.execute(f"""
            SELECT t.id,t.state,t.payload,t.token,t.receipt,t.retry_after,c.reviewed_at,
              (SELECT e.detail FROM events e WHERE e.task_id=t.id AND e.kind='independent_review'
               ORDER BY e.seq DESC LIMIT 1),t.paths
            FROM tasks t LEFT JOIN development_completions c ON c.task_id=t.id
            WHERE t.id IN ({marks})
        """, tuple(originals))}
        # Count current failed rows separately from each task's primary
        # blocker. A missing prerequisite can mask a failed queue state.
        failures = {
            tid: code if code in _FAILURE_CODES else "other"
            for tid, code in db.execute(
                f"SELECT id,failure FROM tasks WHERE state='failed' AND id IN ({marks})",
                tuple(originals))
        }
        # Read all reservations, including non-canonical work, from the
        # same snapshot. A delayed retry only holds its approved scope.
        completed = _reviewed_completed_ids(db)
        reserved = list(db.execute(
            "SELECT paths,payload FROM tasks WHERE state IN ('leased','awaiting_review','review_required')"))
        reserved.extend(
            (paths, payload) for tid, paths, payload in db.execute(
                "SELECT id,paths,payload FROM tasks WHERE state='ready' AND attempts>0 AND retry_after>?",
                (now,))
            if tid in approved and payloads[tid] == payload
            and _dependencies(approved[tid]).issubset(completed))
        occupied = _reservation_keys(reserved)
        unknown_hold = db.execute("""SELECT 1 FROM tasks WHERE
            (state='review_required' AND receipt IS NULL AND publication_ref IS NULL)
            OR (state='leased' AND (expires IS NULL OR expires<=?)) LIMIT 1""",
            (now,)).fetchone() is not None

    scopes = {}
    recorded = set()
    for ident, original in originals.items():
        task = approved.get(ident)
        if task is None:
            scopes[ident] = "missing_scope"
        elif not _original_matches(task, original):
            scopes[ident] = "definition_mismatch"
        elif any(Path(p).name in PROTECTED_FILENAMES for p in task["paths"]):
            scopes[ident] = "protected_scope"
        else:
            scopes[ident] = "matched_scope"
        if ident not in rows:
            continue
        state, payload, token, receipt, _, stamp, review, _ = rows[ident]
        body, evidence = _read_json(receipt), _read_json(review)
        if (ident in completed and state == "completed" and scopes[ident] == "matched_scope"
                and _read_json(payload) == task and type(stamp) is int and 0 <= stamp <= now
                and body.get("task_id") == ident and body.get("lease_token") == token
                and _record_matches(body, evidence, token)):
            recorded.add(ident)

    # Evidence-backed dependency frontier; a legacy completed bit is insufficient.
    # Canonical tasks were already validated as an acyclic graph.
    accepted = set()
    effective_review = {}
    while True:
        new = {ident for ident in recorded - accepted
               if set(originals[ident]["depends_on"]) <= accepted}
        if not new:
            break
        # A task is chain-ready only when its own and all predecessor
        # evidence has been recorded; never backdate a late predecessor.
        for ident in new:
            effective_review[ident] = max([rows[ident][5]] +
                [effective_review[dep] for dep in originals[ident]["depends_on"]])
        accepted.update(new)
    package_members = defaultdict(list)
    for ident, package in mapping.items():
        package_members[package].append(ident)
    package_effective_review = [
        max(effective_review[i] for i in members)
        for members in package_members.values()
        if all(i in accepted for i in members)]
    reasons, by_package = {}, defaultdict(Counter)
    for ident, original in originals.items():
        row = rows.get(ident)
        if ident in accepted:
            reason = "recorded_review_chain"
        elif ident in recorded:
            reason = "reviewed_but_predecessor_evidence_missing"
        elif row and row[0] == "completed":
            reason = "completion_evidence_missing"
        elif scopes[ident] != "matched_scope":
            reason = scopes[ident]
        elif row and (row[1] != payloads[ident] or
                      (row[0] == "ready" and not _stored_path_keys(row[7], row[1]))):
            reason = "queue_scope_drift"
        elif not set(original["depends_on"]) <= accepted:
            reason = "dependency_evidence_missing"
        elif row and row[0] not in ("ready",):
            reason = row[0] if row[0] in ("leased","awaiting_review","review_required","failed") else "unknown_state"
        elif unknown_hold:
            reason = "reconciliation_required"
        elif row and row[4] > now:
            reason = "retry_not_due"
        elif occupied is None or _paths_conflict(
                map(_path_key, approved[ident]["paths"]), occupied):
            reason = "path_reserved"
        else:
            reason = "ready_candidate" if row else "unadmitted_candidate"
        reasons[ident] = reason
        by_package[mapping[ident]][reason] += 1
    return {"observed_at": now, "original_tasks": len(originals), "packages": len(by_package),
            "scope_counts": dict(Counter(scopes.values())),
            "reason_counts": dict(Counter(reasons.values())),
            "failed_queue_rows": {
                "total": len(failures),
                "by_primary_reason": dict(Counter(reasons[tid] for tid in failures)),
                "by_code": dict(Counter(failures.values())),
            },
            "recorded_review_chain_count": len(accepted),
            "recorded_review_last_hour": sum(stamp > now-3600 for stamp in effective_review.values()),
            "recorded_package_chain_count": len(package_effective_review),
            "recorded_task_throughput": _hourly_evidence(effective_review.values(), now),
            "recorded_package_throughput": _hourly_evidence(package_effective_review, now),
            "package_counts": {k: dict(v) for k,v in sorted(by_package.items())},
            "task_reasons": reasons,
            "dependency_frontier": _dependency_frontier(originals, accepted, reasons),
            "next_candidate_ids": [i for i,r in reasons.items() if r in
                                   ("ready_candidate","unadmitted_candidate")][:50],
            "independent_reverification_performed": False, "dispatch_authorized": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("canonical-dir","queue-db","dispatch-catalog","approvals"):
        parser.add_argument("--"+flag, required=True, type=Path)
    args = parser.parse_args()
    report = readiness(args.canonical_dir,args.queue_db,args.dispatch_catalog,args.approvals,
                       now=int(time.time()))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
