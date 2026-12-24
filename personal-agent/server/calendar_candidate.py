"""UX-11 calendar preview: confirmed event identity and duplicate detection.

Pure read-only helper. A trusted caller must establish user confirmation,
calendar scope and receipt provenance. Never grants write permission.
"""
import hashlib
import json
import unicodedata
from datetime import datetime, timezone
from collections.abc import Mapping

BLOCKING = frozenset(("planned", "submitted", "unknown", "confirmed"))


def _scope(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing_calendar_scope")
    return value


def _title(value):
    if not isinstance(value, str):
        raise ValueError("invalid_title")
    result = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not result:
        raise ValueError("invalid_title")
    return result


def _instant(value):
    if not isinstance(value, str):
        raise ValueError("invalid_event_time")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("timezone_required")
        return moment.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid_or_unzoned_event_time") from exc


def event_identity(event):
    """Return a full digest for an explicit scoped, timed event.

    All-day, recurring and ambiguous natural-language events require a
    separate contract and are not silently converted to timed events.
    """
    if not isinstance(event, Mapping):
        raise ValueError("invalid_event")
    if event.get("all_day") is not None and event.get("all_day") is not False:
        raise ValueError("all_day_not_supported")
    if event.get("recurrence"):
        raise ValueError("recurrence_not_supported")
    start = _instant(event.get("start"))
    end = _instant(event.get("end"))
    if end <= start:
        raise ValueError("invalid_event_interval")
    parts = [_scope(event.get("account_scope")), _scope(event.get("calendar_id")),
             _title(event.get("title")), start.isoformat(), end.isoformat()]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False,
                                      separators=(",", ":")).encode()).hexdigest()


def preview_event(event, existing, *, inventory_complete=False):
    """Classify a confirmed candidate using trusted scoped inventory.

    A missing or uncertain inventory never establishes absence. A result
    of candidate is not an authorization to create an external event.
    """
    if not isinstance(event, Mapping) or event.get("user_confirmed") is not True:
        return {"state": "confirmation_required", "write_authorized": False}
    identity = event_identity(event)
    uncertain = failed = False
    for row in existing:
        if not isinstance(row, Mapping):
            uncertain = True
            continue
        try:
            account = _scope(row.get("account_scope"))
            calendar = _scope(row.get("calendar_id"))
        except ValueError:
            uncertain = True
            continue
        if account != event["account_scope"] or calendar != event["calendar_id"]:
            continue
        status = row.get("state")
        if (row.get("verified") is not True or not isinstance(status, str)
                or status not in BLOCKING | {"failed"}):
            uncertain = True
            continue
        try:
            matching = event_identity(row) == identity
        except ValueError:
            uncertain = True
            continue
        if matching and status in BLOCKING:
            return {"state": "duplicate_or_pending", "identity": identity,
                    "write_authorized": False}
        if matching and status == "failed":
            failed = True
    # A verified duplicate blocks even when another attempt failed.
    if uncertain:
        return {"state": "inventory_unknown", "write_authorized": False}
    if failed:
        return {"state": "reconciliation_required", "identity": identity,
                "write_authorized": False}
    if inventory_complete is not True:
        return {"state": "inventory_unknown", "identity": identity,
                "write_authorized": False}
    return {"state": "candidate", "identity": identity,
            "write_authorized": False}
