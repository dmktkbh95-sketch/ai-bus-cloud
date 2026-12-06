import tempfile
import unittest
from pathlib import Path
from budget_ledger import Ledger, BudgetError, periods, LIMITS
from budgeted_pilot import execute_pilot

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.l=Ledger(Path(self.tmp.name)/"ledger.sqlite")
        self.env={"OPENAI_API_KEY":"fake","OPENAI_MODEL":"synthetic-model"}
        self.calls=[]
        self.day,self.month=periods()
        self.kw=dict(cap=32,bound_krw=100,approved_model="synthetic-model",
                     activation_verified=True,env=self.env,transport=self.fake)
    def tearDown(self): self.tmp.cleanup()
    def seed(self):
        z={p:0 for p in LIMITS}
        for p in (self.day,self.month): self.l.seed(p,z,"synthetic test only")
    def fake(self,*args):
        self.calls.append(args)
        self.assertEqual(self.l.status()["unreconciled_or_overrun"],1)
        return {"choices":[{"message":{"content":"OK"},"finish_reason":"stop"}],
                "usage":{"prompt_tokens":8,"completion_tokens":1}}
    def test_deepseek_reserved_path(self):
        self.seed()
        env={"DEEPSEEK_API_KEY":"fake","DEEPSEEK_MODEL":"deepseek-flash"}
        r=execute_pilot(self.l,"ds","synthetic",**dict(self.kw,provider="deepseek",env=env,approved_model="deepseek-flash"))
        self.assertTrue(r["result"]["ok"])
        self.assertFalse(r["billing_reconciled"])
        self.assertEqual(self.l.status()["day_charged_or_reserved_krw"],100)
        self.assertEqual(len(self.calls),1)
        with self.assertRaises(BudgetError):
            execute_pilot(self.l,"other","test",**self.kw)
    def test_missing_activation(self):
        self.seed()
        with self.assertRaisesRegex(BudgetError,"activation_not_verified"):
            execute_pilot(self.l,"a","test",**dict(self.kw,activation_verified=False))
        self.assertEqual(self.calls,[])
    def test_missing_baseline(self):
        with self.assertRaisesRegex(BudgetError,"baseline_missing"):
            execute_pilot(self.l,"a","test",**self.kw)
        self.assertEqual(self.calls,[])
    def test_reservation_and_reconciliation(self):
        self.seed()
        r=execute_pilot(self.l,"a","test",**self.kw)
        self.assertTrue(r["result"]["ok"])
        self.assertIsNone(r["actual_cost_krw"])
        self.assertFalse(r["billing_reconciled"])
        self.assertEqual(self.l.status()["day_charged_or_reserved_krw"],100)
        with self.assertRaises(BudgetError):
            execute_pilot(self.l,"b","test",**self.kw)
        self.assertEqual(len(self.calls),1)
        self.l.settle("a",12,"synthetic authoritative test")
        execute_pilot(self.l,"b","test",**self.kw)
        self.assertEqual(len(self.calls),2)
    def test_transport_error_preserves_hold(self):
        self.seed()
        def fail(*args): raise TimeoutError()
        r=execute_pilot(self.l,"a","test",**dict(self.kw,transport=fail))
        self.assertFalse(r["result"]["ok"])
        self.assertEqual(self.l.status()["unreconciled_or_overrun"],1)
    def test_model_mismatch(self):
        self.seed()
        with self.assertRaisesRegex(BudgetError,"model_or_credential"):
            execute_pilot(self.l,"a","test",**dict(self.kw,approved_model="other"))
        self.assertEqual(self.calls,[])
