"""Offline tests. Numbers below are synthetic, never production evidence."""
import tempfile
import unittest
from pathlib import Path
from budget_ledger import Ledger, BudgetError
from recover_verified_pilot import recover, CALL_ID, DAY, MONTH

class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Ledger(Path(self.tmp.name)/"test.sqlite3")
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO calls VALUES(?,?,?,?,?,NULL,'uncertain',NULL)",
                       (CALL_ID,DAY,MONTH,"claude",50))
        self.data = dict(day=DAY, month=MONTH,
                         day_totals_krw={"openai":0,"claude":3,"gemini":0},
                         month_totals_krw={"openai":20,"claude":33,"gemini":0},
                         pilot_actual_krw=3, evidence="SYNTHETIC TEST ONLY",
                         scope_verified=True)

    def test_no_double_count_and_no_repeat(self):
        self.assertEqual(recover(self.ledger,self.data)["pilot_state"],"settled")
        with self.ledger.transaction() as db:
            self.assertEqual(self.ledger.totals(db,DAY,"day"),self.data["day_totals_krw"])
            self.assertEqual(self.ledger.totals(db,MONTH,"month"),self.data["month_totals_krw"])
        with self.assertRaises(BudgetError):
            recover(self.ledger,self.data)

    def test_missing_evidence_leaves_hold(self):
        self.data["scope_verified"] = False
        with self.assertRaises(BudgetError):
            recover(self.ledger,self.data)
        with self.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM baseline").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT state FROM calls").fetchone()[0],"uncertain")

    def test_overrun_remains_blocked(self):
        self.data["pilot_actual_krw"] = 51
        self.data["day_totals_krw"]["claude"] = 51
        self.data["month_totals_krw"]["claude"] = 81
        self.assertEqual(recover(self.ledger,self.data)["pilot_state"],"overrun")
        with self.assertRaisesRegex(BudgetError,"unreconciled_call_blocks_new_paid_calls"):
            self.ledger.reserve("new","openai",1)

    def test_unexpected_calls_rejected(self):
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO calls VALUES(?,?,?,?,?,NULL,'uncertain',NULL)",
                       ("other",DAY,MONTH,"openai",5))
        with self.assertRaisesRegex(BudgetError,"unexpected_call_history"):
            recover(self.ledger,self.data)

if __name__ == "__main__":
    unittest.main()
