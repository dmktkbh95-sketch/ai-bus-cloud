"""Read-only comparable throughput windows for HARU's existing durable queue.

Counts queue-recorded, lease-bound reviews, not merges, deployed work, or
independently reverified GitHub approvals. Equal windows alone do not prove
equal workload, uptime, or a causal acceleration.
"""
from contextlib import closing
from pathlib import Path
import argparse
import json
import sqlite3
import sys

from backlog_progress_snapshot import _record_matches
from durable_task_queue import _stored_completion_digest


def measure(db_path, *, baseline_end, current_end, window_seconds=3600):
    if (type(window_seconds) is not int or not 60 <= window_seconds <= 86400
            or type(baseline_end) is not int or type(current_end) is not int
            or baseline_end < window_seconds
            or current_end - window_seconds < baseline_end):
        raise ValueError("invalid_nonoverlapping_windows")
    path = Path(db_path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("existing_queue_database_required")
    ends = (baseline_end, current_end)
    rows = [{"start_exclusive": end-window_seconds, "end_inclusive": end,
             "recorded_reviewed": 0, "invalid_evidence": 0}
            for end in ends]
    # Both windows use one snapshot and the existing reviewed_at index.
    # LEFT JOIN prevents orphaned completion records being silently dropped.
    query = """SELECT c.task_id,c.reviewed_at,t.state,t.token,t.receipt,
        (SELECT e.detail FROM events e
         WHERE e.kind='independent_review' AND e.task_id=c.task_id
         ORDER BY e.seq DESC LIMIT 1)
        FROM development_completions c LEFT JOIN tasks t ON t.id=c.task_id
        WHERE c.reviewed_at > ? AND c.reviewed_at <= ?"""
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for row in rows:
            for tid, stamp, state, token, receipt, review in db.execute(
                    query, (row["start_exclusive"], row["end_inclusive"])):
                try:
                    if type(stamp) is not int or state != "completed":
                        raise ValueError("invalid_completion")
                    _stored_completion_digest(tid, token, receipt, review)
                    if not _record_matches(json.loads(receipt), json.loads(review), token):
                        raise ValueError("review_identity_mismatch")
                except (ValueError, TypeError, AttributeError):
                    row["invalid_evidence"] += 1
                else:
                    row["recorded_reviewed"] += 1
            row["recorded_reviews_per_hour"] = round(
                row["recorded_reviewed"] * 3600 / window_seconds, 6)
        # Invalid timestamps cannot be assigned to any observation window.
        bad_stamp = db.execute("""SELECT COUNT(*) FROM development_completions
            WHERE typeof(reviewed_at) != 'integer' OR reviewed_at < 0""").fetchone()[0]
    b, c = rows
    invalid = bool(bad_stamp or b["invalid_evidence"] or c["invalid_evidence"])
    ratio = None
    if not invalid and b["recorded_reviewed"] > 0:
        ratio = round(c["recorded_reviewed"] / b["recorded_reviewed"], 6)
    return {"metric": "queue_recorded_lease_bound_independent_reviews",
            "window_seconds": window_seconds, "baseline": b, "current": c,
            "invalid_timestamp_records": bad_stamp,
            "observed_count_ratio": ratio,
            "ratio_status": "invalid_evidence" if invalid else
                "zero_baseline" if ratio is None else "observed_only",
            "fivefold_observed_count": None if ratio is None else
                c["recorded_reviewed"] >= 5 * b["recorded_reviewed"],
            "continuous_uptime_verified": False, "workload_parity_verified": False,
            "github_review_reverified": False, "merge_or_deploy_verified": False,
            "causal_speedup_verified": False}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True)
    p.add_argument("--baseline-end", type=int, required=True)
    p.add_argument("--current-end", type=int, required=True)
    p.add_argument("--window-seconds", type=int, default=3600)
    args = p.parse_args(argv)
    try:
        report = measure(args.db, baseline_end=args.baseline_end,
                         current_end=args.current_end, window_seconds=args.window_seconds)
    except (ValueError, OSError, sqlite3.Error):
        print(json.dumps({"status": "unavailable"}))
        return 3
    print(json.dumps(report, sort_keys=True))
    return 3 if report["ratio_status"] == "invalid_evidence" else 0


if __name__ == "__main__":
    sys.exit(main())
