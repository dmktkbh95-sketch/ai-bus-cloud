"""Read-only first-sale decision and settlement calculator. Integer KRW, no network."""
import json
import sys

FIELDS = ("qualified_visits", "paid_orders", "gross_krw", "refund_krw",
          "platform_fee_krw", "additional_cost_krw")
def evaluate(row):
    """Use None for unknown. Values must describe the same platform and time window.
    A sale and a verified settlement are distinct; taxes not included in fees
    must be tracked separately, not silently assumed zero.
    """
    if not isinstance(row, dict):
        raise ValueError("object required")
    listed = row.get("purchase_available")
    if listed is not None and type(listed) is not bool:
        raise ValueError("purchase_available must be bool or null")
    values = {}
    for k in FIELDS:
        v = row.get(k)
        if v is not None and (type(v) is not int or v < 0):
            raise ValueError("invalid " + k)
        values[k] = v
    v, n, gross, refund, fee, cost = (values[k] for k in FIELDS)
    if gross is not None and refund is not None and refund > gross:
        raise ValueError("refund exceeds gross in window")
    if n is not None and gross is not None and ((n == 0) != (gross == 0)):
        raise ValueError("paid orders and gross inconsistent")
    net = gross - refund - fee - cost if all(x is not None for x in (gross, refund, fee, cost)) else None
    if listed is not True:
        action = "verify_purchase_link"
    elif n is None:
        action = "verify_paid_orders"
    elif n > 0:
        action = "verify_refunds_fees_and_settlement"
    elif v is None:
        action = "verify_qualified_visits"
    elif v < 25:
        action = "improve_qualified_traffic"
    else:
        action = "review_offer_and_checkout"
    return {"purchase_available": listed, **values,
            "first_paid_order": None if n is None else n > 0,
            "net_before_unrecorded_tax_krw": net,
            "settlement_verified": False,
            "next_action": action,
            "target_visits": 25,
            "note": "Calculated net is not payout confirmation; no inferred missing values."}

if __name__ == "__main__":
    try:
        print(json.dumps(evaluate(json.load(sys.stdin)), ensure_ascii=False, indent=2))
    except (ValueError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
