"""Deterministic contribution-profit comparison; synthetic/public input only."""
import argparse
from decimal import Decimal, InvalidOperation
import json

def amount(value):
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("invalid numeric input") from None
    if not d.is_finite() or d < 0 or d > Decimal("1000000000000000"):
        raise ValueError("input must be finite, nonnegative, and bounded")
    return d

def compare(old_revenue, old_spend, new_revenue, new_spend, margin=None):
    a, b, c, d = map(amount, (old_revenue, old_spend, new_revenue, new_spend))
    def ratio(revenue, spend):
        return str(revenue / spend) if spend else None
    result = {"old_roas_multiple": ratio(a,b), "new_roas_multiple": ratio(c,d),
              "revenue_delta": str(c-a), "spend_delta": str(d-b),
              "margin_basis": "same pre-ad contribution margin in both periods",
              "break_even_margin": None, "contribution_delta": None,
              "decision": "MARGIN_REQUIRED", "incremental_ad_decision": "NOT_ESTABLISHED"}
    if c != a:
        threshold = (d-b)/(c-a)
        if 0 <= threshold <= 1:
            result["break_even_margin"] = str(threshold)
    if margin is not None:
        m = amount(margin)
        if m > 1:
            raise ValueError("margin must be a fraction between 0 and 1")
        before, after = a*m-b, c*m-d
        result.update(old_contribution=str(before), new_contribution=str(after),
                      contribution_delta=str(after-before),
                      decision="NEW_HIGHER" if after>before else "OLD_HIGHER" if after<before else "TIE")
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for field in ("old-revenue","old-spend","new-revenue","new-spend"):
        p.add_argument("--"+field,required=True)
    p.add_argument("--margin", help="Pre-ad contribution margin as fraction, not percent")
    a=p.parse_args()
    try:
        result=compare(a.old_revenue,a.old_spend,a.new_revenue,a.new_spend,a.margin)
    except ValueError as e:
        p.error(str(e))
    print(json.dumps(result,indent=2))

if __name__ == "__main__":
    main()
