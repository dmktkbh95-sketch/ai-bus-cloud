"""Read-only catalog adapters; no inference, no credential logging."""
from provider_check import get
from model_onboard import inventory

ENDPOINTS = {
    "groq": "https://api.groq.com/openai/v1/models",
    "nvidia": "https://integrate.api.nvidia.com/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models",
    "claude": "https://api.anthropic.com/v1/models",
}

def discover(provider, key="", *, transport=get, aliases=None):
    if provider not in ENDPOINTS:
        raise ValueError("unsupported_provider")
    if provider != "openrouter" and not key:
        return {"status":"auth_required","routes":[]}
    headers = {}
    if key:
        if provider == "gemini":
            headers = {"x-goog-api-key":key}
        elif provider == "claude":
            headers = {"x-api-key":key,"anthropic-version":"2023-06-01"}
        else:
            headers = {"Authorization":"Bearer "+key}
    try:
        status, payload = transport(ENDPOINTS[provider], headers)
        if status != 200:
            return {"status":"http_"+str(status),"routes":[]}
        rows = payload.get("data", [])
        if provider == "gemini":
            rows = [{"id":r["name"].removeprefix("models/")}
                    for r in payload.get("models", [])
                    if isinstance(r,dict) and isinstance(r.get("name"),str)
                    and "generateContent" in r.get("supportedGenerationMethods",[])]
        if not isinstance(rows,list):
            raise ValueError("invalid_catalog")
        return {"status":"catalog_received","routes":inventory(provider,rows,aliases),
                "pagination_pending":bool(payload.get("nextPageToken") or payload.get("has_more"))}
    except Exception:
        return {"status":"catalog_unavailable","routes":[]}
