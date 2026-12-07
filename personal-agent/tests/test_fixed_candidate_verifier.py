import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import autonomous_dev as d
from fixed_candidate_verifier import Case,Suite,catalog_digest,FixedCandidateVerifier
class FixedTests(unittest.TestCase):
    def setUp(self):
        self.task=d.ReviewedTask("pure1","Compute absolute difference",
            "personal-agent/research/autonomous_candidates/difference.py",
            "def diff(x,y): return 0","Absolute difference for bounded integer inputs",
            "a"*40,"groq","ollama").payload()
        self.suite=Suite(d.digest(d.canonical(self.task)),"diff",2,
            (Case((1,4),3),Case((4,1),3),Case((0,0),0),Case((-3,2),5)))
        self.verify=FixedCandidateVerifier((self.suite,),trusted_digest=catalog_digest((self.suite,)))
    def check(self,code):
        return self.verify(self.task,code,d.digest(code))
    def test_correct(self):
        r=self.check("def diff(x,y): return x-y if x>=y else y-x")
        self.assertTrue(r["ok"]);self.assertEqual(r["passed"],4)
    def test_wrong(self):
        r=self.check("def diff(x,y): return x-y")
        self.assertFalse(r["ok"]);self.assertEqual(r["passed"],2)
    def test_import_call_attribute_rejected(self):
        for s in ("import os\ndef diff(x,y):return 3",
                  "def diff(x,y): return open('/etc/passwd')",
                  "def diff(x,y): return x.__class__",
                  "def diff(x,y): return 10**1000000",
                  "def diff(x,y): return [i for i in (x,y)]"):
            with self.subTest(s=s):self.assertFalse(self.check(s)["ok"])
    def test_no_signature_side_effect(self):
        for s in ("@print\ndef diff(x,y):return 0",
                  "def diff(x,y=print(1)):return 0",
                  "def diff(x,y):\n x=1\n return x",
                  "def diff(x,y): return 1//0"):
            self.assertFalse(self.check(s)["ok"])
    def test_pinned_catalog(self):
        with self.assertRaises(PermissionError):FixedCandidateVerifier((self.suite,),trusted_digest="f"*64)
        with self.assertRaises(PermissionError):
            self.verify(dict(self.task,base_commit="b"*40),"def diff(x,y):return 0",d.digest("def diff(x,y):return 0"))
    def test_digest_binding(self):
        with self.assertRaises(ValueError):self.verify(self.task,"def diff(x,y):return 0","a"*64)
    def test_type_and_overflow(self):
        self.assertFalse(self.check("def diff(x,y):return x==y")["ok"])
        self.assertFalse(self.check("def diff(x,y):return 1000000000000*1000000000000")["ok"])
    def test_receipt_deterministic(self):
        s="def diff(x,y): return x-y if x>=y else y-x"
        self.assertEqual(self.check(s),self.check(s))
        self.assertNotEqual(self.check(s)["receipt_digest"],d.digest(s))
    def test_duplicate_cases(self):
        invalid=Suite(self.suite.task_digest,"diff",2,(Case((1,2),1),)*3)
        with self.assertRaises(ValueError):catalog_digest((invalid,))
if __name__=="__main__":unittest.main()
