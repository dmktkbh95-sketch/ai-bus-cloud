"""Explicit free-only smoke probe; never invoked automatically."""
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
    if not approved or route is None or not key:
        return "blocked"
    if reserve_free_quota(route.provider, route.model) is not True:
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
