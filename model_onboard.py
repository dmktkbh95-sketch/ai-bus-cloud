"""Offline-safe onboarding core. No network or paid calls by default."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

@dataclass(frozen=True)
class Route:
    provider: str
    model: str
    canonical: str = ""
    free_verified: bool = False

def inventory(provider, rows, aliases=None):
    """Explicit trusted aliases only; unknown cross-provider identity stays unknown."""
    aliases = aliases or {}
    routes = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        model = row.get("id")
        if not isinstance(model, str) or not model.strip():
            continue
        model = model.strip()
        key = (provider, model)
        routes[key] = Route(provider, model, aliases.get(key, ""))
    return list(routes.values())

def verify_batch(routes, probe: Callable, *, approved=False, workers=4, limit=20):
    """Probe contract: injected authorized zero-cost transport, returns HTTP status.
    Caller must enforce provider quota and verify zero price before setting free_verified.
    No retries or automatic promotion here.
    """
    if not approved:
        return []
    if not 1 <= workers <= 8 or not 1 <= limit <= 100:
        raise ValueError("invalid bounds")
    unique = {(r.provider, r.model): r for r in routes if r.free_verified}
    def run(r):
        try:
            status = probe(r)
            outcome = {401:"auth_required",403:"forbidden",429:"rate_limited"}.get(status)
            if outcome is None:
                outcome = "probe_success" if status == 200 else "failed"
        except Exception:
            outcome = "transport_failed"
        return {"provider":r.provider,"model":r.model,"canonical":r.canonical,
                "outcome":outcome}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(run, list(unique.values())[:limit]))

def confirmed_unique(results):
    """Unknown aliases never inflate cross-provider unique model count."""
    return len({r["canonical"] for r in results
                if r["outcome"] == "probe_success" and r["canonical"]})
