import concurrent.futures
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from budget_ledger import Ledger,BudgetError,DAILY,MONTHLY,LIMITS

NOW=dt.datetime(2026,12,4,12,tzinfo=dt.timezone.utc)
ZERO={p:0 for p in LIMITS}
class TestLedger(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"ledger.sqlite"
        self.l=Ledger(self.path)
    def tearDown(self): self.tmp.cleanup()
    def seed(self,day=ZERO,month=ZERO):
        self.l.seed("2026-12-04",day,"synthetic day")
        self.l.seed("2026-12",month,"synthetic month")
    def test_missing_baseline(self):
        with self.assertRaisesRegex(BudgetError,"baseline_missing"): self.l.reserve("a","openai",10,NOW)
    def test_restart_and_duplicate(self):
        self.seed(); self.l.reserve("a","openai",300,NOW); self.l.settle("a",100,"synthetic billing")
        other=Ledger(self.path)
        self.assertEqual(other.status(NOW)["day_charged_or_reserved_krw"],100)
        with self.assertRaisesRegex(BudgetError,"duplicate"): other.reserve("a","openai",10,NOW)
    def test_daily(self):
        baseline={**ZERO,"openai":550,"claude":450}
        self.seed(baseline,baseline)
        with self.assertRaisesRegex(BudgetError,"budget_exceeded"): self.l.reserve("a","openai",1001,NOW)
        self.l.reserve("a","openai",1000,NOW)
        self.assertEqual(self.l.status(NOW)["day_charged_or_reserved_krw"],2000)
    def test_combined_provider_cap(self):
        self.seed(day={**ZERO,"openai":1000,"claude":500})
        with self.assertRaisesRegex(BudgetError,"budget_exceeded"): self.l.reserve("a","deepseek",501,NOW)
        self.l.reserve("a","deepseek",500,NOW)
        self.assertEqual(self.l.status(NOW)["day_charged_or_reserved_krw"],2000)
    def test_above_old_daily_cap_is_allowed(self):
        self.seed()
        self.assertEqual(self.l.reserve("new-cap","openai",1001,NOW)["reserved_krw"],1001)
    def test_declared_policy_matches_active_ledger_limits(self):
        root=Path(__file__).resolve().parent
        policy=json.loads((root/"API_BUDGET_POLICY.json").read_text())
        queue=json.loads((root/"EXECUTIVE_QUEUE.json").read_text())["policy"]["approved_api_budget"]
        self.assertEqual((policy["daily_limit"],queue["daily_krw"],DAILY),(2000,2000,2000))
        self.assertEqual((policy["monthly_limit"],queue["monthly_krw"],MONTHLY),(30000,30000,30000))
        self.assertEqual({p:policy["monthly_provider_limits"][p] for p in LIMITS},LIMITS)
        self.assertIs(queue["paid_execution_enabled"],False)
    def test_provider(self):
        self.seed(month={**ZERO,"openai":14990})
        with self.assertRaisesRegex(BudgetError,"budget_exceeded"): self.l.reserve("a","openai",11,NOW)
    def test_total_month(self):
        self.seed(month={**ZERO,"openai":15000,"claude":10000,"gemini":4999})
        with self.assertRaisesRegex(BudgetError,"budget_exceeded"): self.l.reserve("a","gemini",2,NOW)
    def test_uncertain_blocks_other_provider(self):
        self.seed(); self.l.reserve("a","openai",50,NOW); self.l.uncertain("a")
        with self.assertRaisesRegex(BudgetError,"unreconciled"): Ledger(self.path).reserve("b","claude",1,NOW)
        self.assertEqual(self.l.status(NOW)["day_charged_or_reserved_krw"],50)
        self.l.settle("a",20,"synthetic authoritative"); self.l.reserve("b","claude",1,NOW)
    def test_overrun_retained(self):
        self.seed(); self.l.reserve("a","openai",20,NOW)
        self.assertEqual(self.l.settle("a",25,"synthetic overrun"),"overrun")
        self.assertEqual(self.l.status(NOW)["day_charged_or_reserved_krw"],25)
        with self.assertRaisesRegex(BudgetError,"unreconciled"): self.l.reserve("b","openai",1,NOW)
    def test_concurrent(self):
        self.seed()
        def attempt(i):
            try: Ledger(self.path).reserve(str(i),"openai",800,NOW); return 1
            except BudgetError: return 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(attempt,range(8))),1)
    def test_new_day_fails_closed(self):
        self.seed()
        with self.assertRaisesRegex(BudgetError,"baseline_missing"): self.l.reserve("a","openai",1,NOW+dt.timedelta(days=1))
    def test_bad_cost_and_provider(self):
        self.seed()
        for p,v in [("openai",0),("openai",-1),("openai",True),("openai",1.5),("groq",1)]:
            with self.assertRaises(BudgetError): self.l.reserve("a",p,v,NOW)
    def test_baseline_immutable(self):
        self.seed()
        with self.assertRaisesRegex(BudgetError,"already_exists"): self.l.seed("2026-12",ZERO,"synthetic")
    def test_unverified_reconciliation(self):
        self.seed(); self.l.reserve("a","openai",10,NOW)
        with self.assertRaisesRegex(BudgetError,"evidence_required"): self.l.settle("a",0,"")
        self.assertEqual(self.l.status(NOW)["day_charged_or_reserved_krw"],10)
