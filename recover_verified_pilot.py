"""One-time accounting recovery for the recorded Claude pilot.

Offline only. Requires independently verified, tax/FX-inclusive provider
billing totals that INCLUDE the known pilot exactly once. No key access,
API calls, automatic activation, or inference of missing billing amounts.
The caller's evidence assertion is a contract, not independent verification.
"""
import argparse
import json
from pathlib import Path
from budget_ledger import Ledger, BudgetError, LIMITS, amount

CALL_ID = "AIBUS-PILOT-claude-2026-12"
DAY = "2026-12-05"
MONTH = "2026-12"

def recover(ledger, data):
    required = {"day", "month", "day_totals_krw", "month_totals_krw",
                "pilot_actual_krw", "evidence", "scope_verified"}
    if not isinstance(data, dict) or set(data) != required:
        raise BudgetError("complete_verified_recovery_evidence_required")
    if data["day"] != DAY or data["month"] != MONTH or data["scope_verified"] is not True:
        raise BudgetError("billing_period_or_scope_not_verified")
    evidence = data["evidence"]
    if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 200:
        raise BudgetError("billing_evidence_required")
    actual = amount(data["pilot_actual_krw"])
    totals = {}
    for period, field in ((DAY, "day_totals_krw"), (MONTH, "month_totals_krw")):
        values = data[field]
        if not isinstance(values, dict) or set(values) != set(LIMITS):
            raise BudgetError("complete_billing_evidence_required")
        totals[period] = {p: amount(v) for p, v in values.items()}
    for p in LIMITS:
        if totals[DAY][p] > totals[MONTH][p]:
            raise BudgetError("daily_cost_exceeds_monthly_cost")
    for period in (DAY, MONTH):
        if totals[period]["claude"] < actual:
            raise BudgetError("pilot_not_included_in_billing_totals")
        totals[period]["claude"] -= actual
    with ledger.transaction() as db:
        if db.execute("SELECT COUNT(*) FROM baseline").fetchone()[0] != 0:
            raise BudgetError("existing_baseline_do_not_overwrite")
        rows = db.execute("SELECT id, day, month, provider, reserved, actual, state FROM calls").fetchall()
        expected = [(CALL_ID, DAY, MONTH, "claude", 50, None, "uncertain")]
        if rows != expected:
            raise BudgetError("unexpected_call_history_do_not_modify")
        state = "overrun" if actual > 50 else "settled"
        db.executemany("INSERT INTO baseline VALUES(?,?,?,?)",
                       [(period,p,v,evidence) for period,values in totals.items()
                        for p,v in values.items()])
        n = db.execute("UPDATE calls SET actual=?, state=?, evidence=? WHERE id=? AND state='uncertain'",
                       (actual,state,evidence,CALL_ID)).rowcount
        if n != 1:
            raise BudgetError("reservation_changed")
        for period, column, field in ((DAY,"day","day_totals_krw"),
                                      (MONTH,"month","month_totals_krw")):
            if ledger.totals(db,period,column) != data[field]:
                raise BudgetError("recovery_totals_mismatch")
    return {"recovered": True, "pilot_state": state, "paid_activation": False}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--evidence-file", required=True, type=Path)
    p.add_argument("--apply", action="store_true", required=True)
    args = p.parse_args()
    path = Path.home()/".aibus-direct/api-budget/ledger.sqlite3"
    if not path.is_file() or path.is_symlink():
        raise SystemExit("canonical_ledger_missing_or_symlink")
    data = json.loads(args.evidence_file.read_text())
    print(json.dumps(recover(Ledger(path),data), sort_keys=True))

if __name__ == "__main__":
    main()
