"""One-call integration boundary for the canonical paid executor.
Not a deployed service. No live CLI. Default is offline/fail-closed.
The trusted operator must independently verify pricing, billed usage, balance,
tax/FX, single executor isolation, and all other paid paths before activation.
"""
import ai_bus
from budget_ledger import Ledger, BudgetError

PAID_PROVIDERS = frozenset(("openai", "claude", "gemini"))

def execute_pilot(ledger, call_id, prompt, *, cap, bound_krw, approved_model,
                  activation_verified=False, env=None, transport=None, provider="openai"):
    # The activation flag is an integration contract, not proof of verification.
    # Until a trusted canonical service supplies it, the function cannot call.
    if activation_verified is not True or transport is None:
        raise BudgetError("activation_not_verified")
    if not isinstance(ledger, Ledger) or not isinstance(prompt,str) or not prompt.strip() or len(prompt)>1000:
        raise BudgetError("invalid_pilot_request")
    if type(cap) is not int or not 1<=cap<=256:
        raise BudgetError("pilot_output_cap")
    if not isinstance(provider, str) or provider not in PAID_PROVIDERS:
        raise BudgetError("provider_not_approved_for_paid_pilot")
    env = env if env is not None else {}
    key, model = ai_bus.config(provider, env)
    if not key or not model or model != approved_model:
        raise BudgetError("model_or_credential_not_verified")
    # Atomic reservation before any external transport; no automatic retry.
    hold = ledger.reserve(call_id,provider,bound_krw)
    def reserved_transport(url, headers, body, timeout):
        return transport(url, headers, body, timeout)
    try:
        result = ai_bus.call(provider,prompt,cap=cap,timeout=30,env=env,transport=reserved_transport)
        # Even successful token usage is not authoritative monetary billing.
        # Keep the reservation outstanding until actual provider reconciliation.
        ledger.uncertain(call_id)
        return {"call_id":call_id,"reservation":hold,"result":result,
                "billing_reconciled":False,"actual_cost_krw":None}
    except BaseException:
        # A crash between reserve and request already leaves a blocking hold.
        raise
