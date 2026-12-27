"""Read-only readiness check for externally hosted author routes; not authorization."""
from datetime import datetime, timedelta, timezone
import re

SUPPORTED = {"gemini", "openrouter", "cloudflare"}
FIELDS = {"provider", "model", "verified_at", "expires_at", "remaining_calls",
          "hard_free_cap", "paid_fallback_disabled", "synthetic_only"}
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,159}")
CF_MODEL = re.compile(r"@cf/[A-Za-z0-9][A-Za-z0-9_.-]{0,79}/[A-Za-z0-9][A-Za-z0-9_.-]{0,74}")


def readiness(records, *, now):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("timezone-aware clock required")
    now = now.astimezone(timezone.utc)
    results, seen = [], set()
    for r in records:
        if type(r) is not dict or r.keys() != FIELDS:
            raise ValueError("invalid evidence fields")
        p, m = r["provider"], r["model"]
        if type(p) is not str or p not in SUPPORTED or type(m) is not str or not (CF_MODEL.fullmatch(m) if p == "cloudflare" else MODEL.fullmatch(m)):
            raise ValueError("unsupported route identity")
        if (p, m) in seen:
            raise ValueError("duplicate route")
        seen.add((p, m))
        checked, expiry = (datetime.fromisoformat(r[k]) for k in ("verified_at", "expires_at"))
        if checked.utcoffset() is None or expiry.utcoffset() is None:
            raise ValueError("timezone-aware evidence required")
        remaining = r["remaining_calls"]
        if type(remaining) is not int or remaining < 0:
            raise ValueError("invalid quota")
        if any(type(r[k]) is not bool for k in ("hard_free_cap", "paid_fallback_disabled", "synthetic_only")):
            raise ValueError("invalid policy flags")
        if not checked <= now < expiry or now - checked > timedelta(hours=24) or expiry <= checked:
            reason = "stale_or_invalid_window"
        elif not (r["hard_free_cap"] and r["paid_fallback_disabled"] and r["synthetic_only"]):
            reason = "unsafe_policy"
        elif remaining == 0:
            reason = "quota_exhausted"
        else:
            reason = "ready_for_independent_review"
        results.append({"provider": p, "model": m, "status": reason})
    return {"routes": results, "execution_authorized": False}
