"""Build a synthetic probe for the existing router, without network or authorization."""
from route_readiness import readiness
import providers

PROMPT = "Reply with OK."
SYSTEM = "Synthetic connectivity test. No tools."


def prepare_probe(record, *, now):
    result = readiness([record], now=now)["routes"][0]
    provider, model = result["provider"], result["model"]
    status = result["status"]
    if status != "ready_for_independent_review":
        return {"status": status, "execution_authorized": False}
    if provider not in ("gemini", "openrouter") or provider not in providers.FREE_MODELS:
        return {"status": "router_adapter_missing", "execution_authorized": False}
    if model not in providers.FREE_MODELS[provider] or (provider == "openrouter" and not model.endswith(":free")):
        return {"status": "model_not_allowlisted", "execution_authorized": False}
    context = {"system": SYSTEM, "messages": [{"role": "user", "content": PROMPT}]}
    payload = providers.build_payload(provider, model, context)
    if provider == "gemini":
        payload["generationConfig"].update(temperature=0, maxOutputTokens=8)
    else:
        payload.update(temperature=0, max_tokens=8, stream=False)
        # Do not permit OpenRouter routing to providers that charge more than zero.
        payload["provider"] = {"max_price": {"prompt": 0, "completion": 0}, "allow_fallbacks": False}
    return {"status": "synthetic_payload_prepared", "provider": provider, "model": model,
            "payload": payload, "execution_authorized": False}
