"""Admission gate for explicitly approved free-only routes. No network."""
from decimal import Decimal, InvalidOperation
from model_onboard import Route

def zero_price(value):
    if not isinstance(value,(str,int,float)) or isinstance(value,bool):
        return False
    try:
        d=Decimal(str(value))
        return d.is_finite() and d == 0
    except (InvalidOperation,ValueError):
        return False

def admit_openrouter(row, approved_ids, canonical=""):
    """Catalog pricing is necessary but not sufficient: explicit route approval required."""
    if not isinstance(row,dict):
        return None
    model=row.get("id")
    if not isinstance(model,str) or not model.endswith(":free") or model not in approved_ids:
        return None
    pricing=row.get("pricing")
    if not isinstance(pricing,dict) or not all(zero_price(pricing.get(k)) for k in ("prompt","completion")):
        return None
    if any(not zero_price(v) for v in pricing.values()):
        return None
    return Route("openrouter",model,canonical,True)

def generation_evidence(expected_model, status, payload):
    """Require a nonempty assistant response and exact reported route identity."""
    if status != 200 or not isinstance(payload,dict) or payload.get("model") != expected_model:
        return False
    choices=payload.get("choices")
    if not isinstance(choices,list) or not choices or not isinstance(choices[0],dict):
        return False
    message=choices[0].get("message")
    return isinstance(message,dict) and message.get("role")=="assistant" and isinstance(message.get("content"),str) and bool(message["content"].strip())
