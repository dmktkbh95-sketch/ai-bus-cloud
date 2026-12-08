"""Explicit free-only smoke probe; never invoked automatically."""
from concurrent.futures import ThreadPoolExecutor
import json
import urllib.request
import urllib.error
from ai_bus import NoRedirect
from model_free_gate import admit_openrouter, generation_evidence

URL = "https://openrouter.ai/api/v1/chat/completions"

def post(url, headers, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as response:
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError("response_too_large")
            return response.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        return status, {}

def probe(row, approved_ids, key, *, reserve_free_quota, transport=post, approved=False):
    """Caller supplies fresh trusted pricing and atomic free-quota reservation.
    No fallback, retries, paid route or secret logging. Quota is consumed on attempt.
    """
    route = admit_openrouter(row, approved_ids)
    if approved is not True or route is None or not key:
        return "blocked"
    try:
        reserved = reserve_free_quota(route.provider, route.model)
    except Exception:
        return "quota_unverified"
    if reserved is not True:
        return "quota_blocked"
    body = {"model":route.model,"messages":[{"role":"user","content":"Reply OK."}],
            "max_tokens":8,"stream":False,
            "provider":{"allow_fallbacks":False,"max_price":{"prompt":0,"completion":0}}}
    try:
        status, payload = transport(URL, {"Authorization":"Bearer "+key,
                                         "Content-Type":"application/json"}, body)
        if generation_evidence(route.model,status,payload):
            return "generation_verified"
        return {401:"auth_required",403:"forbidden",429:"rate_limited"}.get(status,"unverified")
    except Exception:
        return "transport_failed"


def probe_batch(rows, approved_ids, key, *, reserve_free_quota, transport=post,
                approved=False, workers=4, limit=20):
    """Return one outcome for each eligible route, not a count of models in use.

    rows must be one fresh trusted catalog receipt. The quota callback must
    be thread-safe and atomically reserve this route's quota before transport.
    Disagreement between duplicate pricing records fails closed for that route.
    """
    if approved is not True or not key:
        return []
    if type(workers) is not int or type(limit) is not int or not 1 <= workers <= 8 or not 1 <= limit <= 100:
        raise ValueError("invalid bounds")
    approved_ids = frozenset(approved_ids)
    eligible, blocked = {}, set()
    for row in rows:
        route = admit_openrouter(row, approved_ids)
        if route is None:
            model = row.get("id") if isinstance(row, dict) else None
            if isinstance(model, str) and model in approved_ids:
                blocked.add(model)
            continue
        # Own a copy; do not hold a mutable catalog row across worker threads.
        eligible.setdefault(route.model, {"id": route.model, "pricing": dict(row["pricing"])})
    candidates = [(model, row) for model, row in eligible.items() if model not in blocked][:limit]
    if not candidates:
        return []

    def invoke(candidate):
        model, row = candidate
        outcome = probe(row, approved_ids, key, approved=True,
                        reserve_free_quota=reserve_free_quota, transport=transport)
        return {"provider": "openrouter", "model": model, "outcome": outcome}

    with ThreadPoolExecutor(max_workers=min(workers, len(candidates))) as pool:
        return list(pool.map(invoke, candidates))
