"""Offline marketing planning tool: preserve a baseline contribution-profit target.

Inputs are hypothetical KRW integers and pre-ad contribution margins in basis
points. The ceiling is a scenario constraint, not an attribution or causal claim.
No API calls, file reads or side effects.
"""
from fractions import Fraction

MAX_KRW = 10**15

def _krw(value):
    if type(value) is not int or not 0 <= value <= MAX_KRW:
        raise ValueError("KRW must be a bounded nonnegative integer")
    return value

def _margin(value):
    if type(value) is not int or not 0 <= value <= 10000:
        raise ValueError("margin must be integer basis points (0..10000)")
    return Fraction(value, 10000)

def plan(baseline_revenue, baseline_spend, baseline_margin_bps,
         forecast_revenue, forecast_margin_bps, proposed_spend):
    """Return the maximum integer ad spend preserving baseline contribution.

    Margins must exclude advertising expense. The two periods may have different
    margins. If forecast gross contribution cannot reach the baseline even with
    zero advertising, the ceiling is None, not zero.
    """
    br, bs, fr, ps = map(_krw, (baseline_revenue, baseline_spend,
                               forecast_revenue, proposed_spend))
    bm, fm = map(_margin, (baseline_margin_bps, forecast_margin_bps))
    baseline = br * bm - bs
    available = fr * fm - baseline
    ceiling = available.numerator // available.denominator if available >= 0 else None
    delta = fr * fm - ps - baseline
    return {
        "baseline_contribution_krw": str(baseline),
        "max_ad_spend_krw": ceiling,
        "proposed_spend_krw": ps,
        "headroom_krw": None if ceiling is None else ceiling - ps,
        "proposed_contribution_delta_krw": str(delta),
        "decision": ("INFEASIBLE_EVEN_AT_ZERO_SPEND" if ceiling is None
                     else "WITHIN_SCENARIO_CEILING" if ps <= ceiling
                     else "ABOVE_SCENARIO_CEILING"),
        "baseline_loss_warning": baseline < 0,
        "incrementality": "NOT_ESTABLISHED",
        "assumption": "forecast revenue and pre-ad margins are scenario inputs",
    }

if __name__ == "__main__":
    import json
    print(json.dumps(plan(3000000, 1000000, 4000, 2000000, 4000, 500000),
                     ensure_ascii=False, indent=2))
