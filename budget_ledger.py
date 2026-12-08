"""Offline-first paid-call reservation ledger. One canonical DB / one paid executor.
No network, no credentials, no automatic top-ups. Integration is NOT yet deployed.
All amounts are conservative integer KRW (tax and FX included by caller).
"""
import sqlite3
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
from contextlib import closing, contextmanager
from uuid import uuid4

LIMITS = {"openai":15000,"claude":10000,"gemini":5000}
DAILY = 2000
MONTHLY = 30000
KST = ZoneInfo("Asia/Seoul")

class BudgetError(ValueError):
    pass

def amount(v):
    if type(v) is not int or v < 0:
        raise BudgetError("amount_requires_nonnegative_integer_krw")
    return v

def periods(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        raise BudgetError("timezone_required")
    now = now.astimezone(KST)
    return now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")

class Ledger:
    def __init__(self, path):
        if str(path) == ":memory:":
            raise BudgetError("persistent_path_required")
        self.path = Path(path)
        if not self.path.parent.is_dir():
            raise BudgetError("ledger_directory_missing")
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS baseline (
                period TEXT NOT NULL, provider TEXT NOT NULL, amount INTEGER NOT NULL,
                evidence TEXT NOT NULL, PRIMARY KEY(period,provider))""")
            db.execute("""CREATE TABLE IF NOT EXISTS calls (
                id TEXT PRIMARY KEY, day TEXT NOT NULL, month TEXT NOT NULL,
                provider TEXT NOT NULL, reserved INTEGER NOT NULL,
                actual INTEGER, state TEXT NOT NULL, evidence TEXT)""")
    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()
    def seed(self, period, usage, evidence):
        """Immutable baseline established from verified billing, before first call for period.
        Do not reseed on restart. Caller must establish accurate scope and no other spend path.
        """
        import re
        if not isinstance(period,str) or not re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?",period):
            raise BudgetError("invalid_period")
        if set(usage) != set(LIMITS) or not isinstance(evidence,str) or not evidence.strip() or len(evidence)>200:
            raise BudgetError("complete_billing_evidence_required")
        with self.transaction() as db:
            column = "day" if len(period)==10 else "month"
            if db.execute(f"SELECT 1 FROM calls WHERE {column}=? LIMIT 1",(period,)).fetchone():
                raise BudgetError("baseline_after_calls_forbidden")
            if db.execute("SELECT 1 FROM baseline WHERE period=?",(period,)).fetchone():
                raise BudgetError("baseline_already_exists")
            db.executemany("INSERT INTO baseline VALUES(?,?,?,?)",[(period,p,amount(v),evidence) for p,v in usage.items()])
    @staticmethod
    def totals(db, period, column):
        rows = db.execute("SELECT provider,amount FROM baseline WHERE period=?",(period,)).fetchall()
        if set(p for p,_ in rows)!=set(LIMITS):
            raise BudgetError("billing_baseline_missing")
        totals = dict(rows)
        for p,v in db.execute(f"SELECT provider,SUM(CASE WHEN actual IS NULL THEN reserved ELSE actual END) FROM calls WHERE {column}=? GROUP BY provider",(period,)):
            totals[p] += v
        return totals
    def reserve(self, call_id, provider, max_cost_krw, now=None):
        """Reserve worst-case cost before transport. Stable call_id is never reusable."""
        day,month=periods(now)
        if provider not in LIMITS or not isinstance(call_id,str) or not call_id or len(call_id)>160:
            raise BudgetError("invalid_call_or_provider")
        v=amount(max_cost_krw)
        if v == 0:
            raise BudgetError("paid_reservation_must_be_positive")
        with self.transaction() as db:
            if db.execute("SELECT 1 FROM calls WHERE id=?",(call_id,)).fetchone():
                raise BudgetError("duplicate_call")
            if db.execute("SELECT 1 FROM calls WHERE state IN ('reserved','uncertain','overrun') LIMIT 1").fetchone():
                raise BudgetError("unreconciled_call_blocks_new_paid_calls")
            d=self.totals(db,day,"day"); m=self.totals(db,month,"month")
            if sum(d.values())+v>DAILY or sum(m.values())+v>MONTHLY or m[provider]+v>LIMITS[provider]:
                raise BudgetError("budget_exceeded")
            db.execute("INSERT INTO calls VALUES(?,?,?,?,?,NULL,'reserved',NULL)",(call_id,day,month,provider,v))
        return {"id":call_id,"reserved_krw":v,"day":day,"month":month}
    def uncertain(self, call_id):
        with self.transaction() as db:
            if db.execute("UPDATE calls SET state='uncertain' WHERE id=? AND state='reserved'",(call_id,)).rowcount!=1:
                raise BudgetError("invalid_reservation")
    def settle(self, call_id, billed_krw, evidence):
        """Only authoritative billing reconciliation may release reserved balance."""
        v=amount(billed_krw)
        if not isinstance(evidence,str) or not evidence.strip() or len(evidence)>200:
            raise BudgetError("billing_evidence_required")
        with self.transaction() as db:
            row=db.execute("SELECT reserved,state FROM calls WHERE id=?",(call_id,)).fetchone()
            if row is None or row[1] not in ("reserved","uncertain"):
                raise BudgetError("invalid_reservation")
            state="overrun" if v>row[0] else "settled"
            db.execute("UPDATE calls SET actual=?,state=?,evidence=? WHERE id=?",(v,state,evidence,call_id))
        return state
    @staticmethod
    def _status(db, now):
        day,month=periods(now)
        d=Ledger.totals(db,day,"day"); m=Ledger.totals(db,month,"month")
        holds=db.execute("SELECT COUNT(*) FROM calls WHERE state IN ('reserved','uncertain','overrun')").fetchone()[0]
        return {"day":day,"month":month,"day_charged_or_reserved_krw":sum(d.values()),"month_charged_or_reserved_krw":sum(m.values()),"provider_month_krw":m,"unreconciled_or_overrun":holds}

    def status(self, now=None):
        with self.transaction() as db:
            return self._status(db, now)

    @staticmethod
    def read_status(path, now=None):
        """Read the shared ledger without creating a DB or taking a write lock."""
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("BEGIN")
            return Ledger._status(db, now)

