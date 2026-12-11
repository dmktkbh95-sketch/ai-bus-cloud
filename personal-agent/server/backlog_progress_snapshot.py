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

STATES = frozenset(("ready", "leased", "awaiting_review", "review_required",
                    "completed", "failed"))
SHA = re.compile(r"[0-9a-f]{40}")


def _read_json(raw):
    try:
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _record_matches(receipt, event):
    model = receipt.get("model")
    author = model.get("model") if isinstance(model, dict) else None
    reviewer = event.get("reviewer")
    sha = receipt.get("commit_sha")
    return (isinstance(sha, str) and SHA.fullmatch(sha) is not None
            and event.get("approved") is True and event.get("commit_sha") == sha
            and isinstance(author, str) and bool(author.strip())
            and isinstance(reviewer, str) and bool(reviewer.strip())
            and author.strip().casefold() != reviewer.strip().casefold()
            and isinstance(event.get("evidence"), str) and bool(event["evidence"].strip())
            and event.get("pr_url") == receipt.get("pr_url")
            and (receipt.get("publication") == "local_only"
                 and receipt.get("pr_url") is None
                 or isinstance(receipt.get("pr_url"), str)
                 and bool(re.fullmatch(
                     r"https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/[1-9][0-9]*",
                     receipt["pr_url"]))))


def backlog_snapshot(catalog_dir, db_path, *, now):
    """Read one consistent existing SQLite snapshot; never create a database."""
    if type(now) is not int or now < 0:
        raise ValueError("invalid_observation_time")
    canonical = canonical_tasks(catalog_dir)
    path = Path(db_path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("invalid_queue_database")
    counts = Counter()
    recorded = recent = mismatch = 0
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows = {row[0]: row[1:] for row in db.execute(
            "SELECT id,state,receipt FROM tasks") if row[0] in canonical}
        completions = dict(db.execute("SELECT task_id,reviewed_at FROM development_completions"))
        reviews = {}
        for ident, raw in db.execute(
                "SELECT task_id,detail FROM events WHERE kind='independent_review' ORDER BY seq"):
            if ident in canonical:
                reviews[ident] = _read_json(raw)
        for ident in canonical:
            if ident not in rows:
                counts["not_in_queue"] += 1
                continue
            state, raw = rows[ident]
            counts[state if state in STATES else "unknown_state"] += 1
            if state != "completed":
                continue
            stamp = completions.get(ident)
            if (type(stamp) is int and 0 <= stamp <= now
                    and _record_matches(_read_json(raw), reviews.get(ident, {}))):
                recorded += 1
                recent += int(now - 3600 < stamp <= now)
            else:
                mismatch += 1
    return {"original_tasks": len(canonical), "counts": dict(counts),
            "queue_recorded_reviewed": recorded, "queue_recorded_last_hour": recent,
            "completed_without_matching_record": mismatch,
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
