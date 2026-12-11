"""Durable free-quota reservation for cooperating workers (no provider calls)."""
from datetime import date, datetime
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
MAX_STATE_BYTES = 65536
MAX_PROVIDERS = 128


def _unique_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate_quota_key")
    return data


def _read(path, day):
    with path.open("rb") as handle:
        raw = handle.read(MAX_STATE_BYTES + 1)
    if len(raw) > MAX_STATE_BYTES:
        raise ValueError("quota_state_too_large")
    data = json.loads(raw, object_pairs_hook=_unique_keys)
    if not isinstance(data, dict) or set(data) != {"day", "counts"}:
        raise ValueError("invalid_quota_state")
    old_day = date.fromisoformat(data["day"])
    counts = data["counts"]
    if (data["day"] != old_day.isoformat() or old_day > day
            or not isinstance(counts, dict) or len(counts) > MAX_PROVIDERS
            or any(not NAME.fullmatch(k) or type(v) is not int or v < 0
                   for k, v in counts.items())):
        raise ValueError("invalid_quota_state")
    return counts if old_day == day else {}


def _save(path, day, counts):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write((json.dumps({"day":day.isoformat(),"counts":counts},
                                  sort_keys=True) + "\n").encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
        temp = None
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def reserve(path, provider, limit, *, now=None):
    """Return True only after a valid existing quota is charged and durably saved.

    The caller must verify exact-route zero cost and vendor entitlement separately.
    All writers must use the same lock; never mix this with a legacy writer.
    An uninitialized/missing ledger requires operator reconciliation, not guessing.
    """
    if (not isinstance(provider, str) or not NAME.fullmatch(provider)
            or type(limit) is not int or not 1 <= limit <= 100000):
        return False
    if now is not None and (not isinstance(now, datetime) or now.utcoffset() is None):
        return False
    path = Path(path)
    if not path.is_file():
        return False
    lock = path.with_name(path.name + ".lock")
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            current = now if now is not None else datetime.now(KST)
            day = current.astimezone(KST).date()
            counts = _read(path, day)
            if provider not in counts and len(counts) >= MAX_PROVIDERS:
                return False
            if counts.get(provider, 0) >= limit:
                return False
            counts[provider] = counts.get(provider, 0) + 1
            _save(path, day, counts)
        return True
    except (OSError, ValueError, TypeError):
        # Never call after uncertainty about whether the reservation persisted.
        return False
