import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from deepseek_uncertainty import Evidence, Policy, Decision, estimate
from deepseek_review import Receipt, ActionClaim, detect, analyze_failures
from deepseek_bench import evaluate

class S1(unittest.TestCase):
    def test_uncertainty(self):
        self.assertEqual(estimate("x",[]).decision,Decision.ABSTAIN)
        s=Evidence("s",.9,"supports")
        self.assertEqual(estimate("x",[s]).decision,Decision.ANSWER)
        self.assertFalse(estimate("x",[s]).calibrated)
        self.assertEqual(estimate("x",[Evidence("s",.2,"supports")]).decision,Decision.HEDGE)
        self.assertEqual(estimate("x",[s,s],Policy(min_support=2)).decision,Decision.ABSTAIN)
        self.assertEqual(estimate("x",[s,Evidence("s",.9,"contradicts")]).decision,Decision.ABSTAIN)
        self.assertEqual(estimate("x",[s,Evidence("t",.9,"contradicts")]).decision,Decision.ABSTAIN)
        for invalid in (float("nan"),float("inf"),-1,2,True):
            with self.assertRaises(ValueError): estimate("x",[Evidence("s",invalid,"supports")])
    def test_receipts(self):
        c=ActionClaim("a","calendar","event")
        for status,reason in (("unknown","outcome_unknown"),("not_applied","receipt_not_applied")):
            r=detect("",receipts=[Receipt("a","calendar","event",status)],action_claims=[c])
            self.assertEqual(r["findings"][0].reason,reason)
        self.assertEqual(detect("",receipts=[Receipt("a","email","event","applied")],action_claims=[c])["findings"][0].reason,"receipt_missing_or_mismatch")
        r=detect("추가했습니다.",receipts=[Receipt("a","calendar","event","applied")],action_claims=[c])
        self.assertFalse(r["free_text_verified"])
        self.assertEqual(r["findings"][0].reason,"free_text_action_claim_not_verified")
    def test_citations_and_semantics(self):
        self.assertEqual(detect("x",["doc:12"],cited_ids=["doc:1"])["findings"][0].reason,"citation_id_not_registered")
        self.assertEqual(detect("x",["doc:12"],cited_ids=["doc:12"])["findings"],())
        self.assertEqual(detect("지구는 평평합니다.")["semantic_verification"],"not_performed")
    def test_failure(self):
        r=analyze_failures([{"reason":"timeout","outcome":"unknown"},{"reason":"timeout"},{"reason":"approval_expired","outcome":"unknown"},{"reason":"secret raw text"},None,{"reason":[]}])
        self.assertEqual([x["recommendation"] for x in r["items"]],["read_only_reconcile","manual_review","abort","manual_review","manual_review","manual_review"])
        self.assertNotIn("secret raw text",str(r))
        self.assertFalse(r["executes"])
    def test_bench(self):
        cases=[{"case_id":"u","module":"uncertainty","input":{"claim":"x"},"expected":"abstain"},
               {"case_id":"wrong","module":"uncertainty","input":{"claim":"x"},"expected":"answer"},
               {"case_id":"h","module":"hallucination","input":{"answer":"추가했습니다."},"expected":["free_text_action_claim_not_verified"]},
               {"case_id":"f","module":"failure","input":{"rows":[{"reason":"provider_unknown"}]},"expected":["read_only_reconcile"]},
               {"case_id":"missing","module":"failure","input":{"rows":[]}}]
        r=evaluate(cases)
        self.assertEqual((r["total"],r["passed"],r["failed"]),(5,3,2))
        self.assertEqual(r["results"][1]["reason"],"expected_mismatch")
        self.assertFalse(r["results"][4]["ok"])

if __name__=="__main__": unittest.main()
