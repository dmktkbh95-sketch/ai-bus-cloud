"""Offline observability for canonical backlog, worker and provider evidence.

No network, queue mutation, admission, or inference authorization. A recorded
review is not an independently re-verified GitHub review or canonical acceptance.
"""
from collections import Counter
from contextlib import closing
from pathlib import Path
import json
import re
import sqlite3
from canonical_backlog_intake import canonical_tasks
from autonomous_code_loop import _approved_tasks
from durable_task_queue import _valid_stored_receipt

STATES = frozenset(("ready", "leased", "awaiting_review", "review_required",
                    "completed", "failed"))
SHA = re.compile(r"[0-9a-f]{40}")


def _read_json(raw):
    try:
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError, RecursionError):
        return {}


def _record_matches(receipt, event, token):
    model = receipt.get("model")
    author = model.get("model") if isinstance(model, dict) else None
    reviewer = event.get("reviewer")
    sha = receipt.get("commit_sha")
    explicit_author = receipt.get("author", author)
    return (type(token) is int and token > 0
            and type(event.get("lease_token")) is int and event["lease_token"] == token
            and ("lease_token" not in receipt or type(receipt["lease_token"]) is int
                 and receipt["lease_token"] == token)
            and isinstance(explicit_author, str) and bool(explicit_author.strip())
            and isinstance(sha, str) and SHA.fullmatch(sha) is not None
            and event.get("approved") is True and event.get("commit_sha") == sha
            and isinstance(author, str) and bool(author.strip())
            and isinstance(reviewer, str) and bool(reviewer.strip())
            and author.strip().casefold() != reviewer.strip().casefold()
            and explicit_author.strip().casefold() != reviewer.strip().casefold()
            and isinstance(event.get("evidence"), str) and bool(event["evidence"].strip())
            and event.get("pr_url") == receipt.get("pr_url")
            and (receipt.get("publication") == "local_only"
                 and receipt.get("pr_url") is None
                 or isinstance(receipt.get("pr_url"), str)
                 and bool(re.fullmatch(
                     r"https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/[1-9][0-9]*",
                     receipt["pr_url"]))))


def backlog_snapshot(catalog_dir, db_path, *, now, dispatch_catalog=None, approvals=None):
    """Read one consistent existing SQLite snapshot; never create a database."""
    if type(now) is not int or now < 0:
        raise ValueError("invalid_observation_time")
    canonical = canonical_tasks(catalog_dir)
    if (dispatch_catalog is None) != (approvals is None):
        raise ValueError("both_approval_inputs_required")
    approved = {}
    if dispatch_catalog is not None:
        for task in _approved_tasks(dispatch_catalog, approvals):
            ident = task["id"]
            if ident in approved:
                raise ValueError("duplicate_approved_task")
            approved[ident] = task
    path = Path(db_path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("invalid_queue_database")
    counts = Counter()
    recorded = recent = mismatch = definition_mismatch = scoped = 0
    placeholders = ",".join("?" for _ in canonical)
    ids = tuple(canonical)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows = {row[0]: row[1:] for row in db.execute(
            f"SELECT id,state,receipt,token,payload FROM tasks WHERE id IN ({placeholders})", ids)}
        completions = dict(db.execute(
            f"SELECT task_id,reviewed_at FROM development_completions WHERE task_id IN ({placeholders})", ids))
        # Retrieve only the latest event for completed canonical IDs rather
        # than decoding the entire historical review stream.
        reviews = dict(db.execute(f"""
            SELECT t.id, (SELECT e.detail FROM events e
                WHERE e.kind='independent_review' AND e.task_id=t.id
                ORDER BY e.seq DESC LIMIT 1)
            FROM tasks t WHERE t.state='completed' AND t.id IN ({placeholders})
        """, ids))
        for ident in canonical:
            if ident not in rows:
                counts["not_in_queue"] += 1
                continue
            state, raw, token, payload = rows[ident]
            counts[state if state in STATES else "unknown_state"] += 1
            if state != "completed":
                continue
            definition = _read_json(payload)
            original = canonical[ident]
            # A scope-bound dispatch can append a trusted implementation brief;
            # otherwise require the original definition fields exactly.
            bound = approved.get(ident)
            exact_original = all(definition.get(k) == original.get(k)
                                 for k in ("id", "title", "text", "depends_on"))
            exact_scope = (bound is not None and definition == bound
                           and all(bound.get(k) == original.get(k)
                                   for k in ("id", "title", "depends_on"))
                           and (bound.get("text") == original["text"]
                                or isinstance(bound.get("text"), str)
                                and bound["text"].startswith(original["text"] + "\nImplementation constraints: ")))
            stamp = completions.get(ident)
            receipt = _read_json(raw)
            if not (exact_original or exact_scope):
                definition_mismatch += 1
                mismatch += 1
            elif (type(stamp) is int and 0 <= stamp <= now
                    and _valid_stored_receipt(receipt, ident, token)
                    and _record_matches(receipt, _read_json(reviews.get(ident)), token)):
                recorded += 1
                recent += int(now - 3600 < stamp <= now)
                scoped += int(exact_scope)
            else:
                mismatch += 1
    return {"original_tasks": len(canonical), "counts": dict(counts),
            "queue_recorded_reviewed": recorded, "queue_recorded_last_hour": recent,
            "completed_without_matching_record": mismatch,
            "completed_definition_mismatch": definition_mismatch,
            "queue_recorded_scope_matched": scoped,
            "current_scope_checked": dispatch_catalog is not None,
            "independent_reverification_performed": False}


def worker_observation(record, *, now, stale_after=300):
    """Classify timestamp freshness, not process liveness or inference readiness."""
    if (type(now) is not int or now < 0 or type(stale_after) is not int
            or not 1 <= stale_after <= 3600):
        raise ValueError("invalid_observation_window")
    if not isinstance(record, dict):
        return {"freshness": "missing", "age_seconds": None, "liveness_verified": False}
    stamp = record.get("observed_at")
    if type(stamp) is not int or not 0 <= stamp <= now:
        return {"freshness": "invalid", "age_seconds": None, "liveness_verified": False}
    age = now - stamp
    return {"freshness": "stale" if age > stale_after else "recent",
            "age_seconds": age, "liveness_verified": False}


def provider_observation(status, metadata=None):
    """Interpret existing provider status without calling or authorizing providers.

    API key presence, inventory, metadata authentication and observed inference
    are distinct. Do not expose credential values or infer current free quota.
    """
    status = status if isinstance(status, dict) else {}
    metadata = metadata if isinstance(metadata, dict) else {}
    rows = {}
    for provider in ("gemini", "groq", "openrouter", "claude", "openai",
                     "deepseek", "nvidia", "cloudflare", "cohere", "ollama"):
        if provider == "ollama":
            item = status.get(provider)
            item = item if isinstance(item, dict) else {}
            rows[provider] = {"inventory_reachable": item.get("reachable") is True,
                              "inference_verified": False, "dispatch_authorized": False}
            continue
        item = metadata.get(provider)
        item = item if isinstance(item, dict) else {}
        rows[provider] = {"key_present": status.get(provider) is True
                          or item.get("key_present") is True,
                          "metadata_auth_verified": item.get("auth_verified") is True,
                          "model_found": item.get("model_found") is True,
                          "inference_verified": False, "free_quota_verified": False,
                          "dispatch_authorized": False}
    return rows
