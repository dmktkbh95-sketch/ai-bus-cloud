import unittest
import sys
from pathlib import Path
from dataclasses import replace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from evidence_learning_pilot import Observation, Lesson, rank, approved_procedures

D = "a"*64
CASES = ("c1","c2","c3","c4","c5")
def observations(route, offset, passed=5, latency=100):
    return [Observation(route, case, D, i<passed, latency, f"{offset+i:064x}") for i,case in enumerate(CASES)]

class EvidenceTests(unittest.TestCase):
    def test_accuracy_over_speed(self):
        out=rank(["a","b"], CASES, D, observations("a",1,4,1)+observations("b",20,5,500))
        self.assertEqual([x["route"] for x in out["ranked"]], ["b","a"])
    def test_equal_accuracy_speed(self):
        out=rank(["a","b"], CASES, D, observations("a",1,5,100)+observations("b",20,5,10))
        self.assertEqual(out["ranked"][0]["route"], "b")
    def test_missing_is_not_zero(self):
        out=rank(["a","b"], CASES, D, observations("a",1)+observations("b",20)[:-1])
        self.assertEqual(out["excluded_incomplete"], ["b"])
    def test_duplicate_case(self):
        rows=observations("a",1)
        with self.assertRaisesRegex(ValueError,"duplicate_evidence"):
            rank(["a"],CASES,D,rows+[replace(rows[0], receipt_digest="b"*64)])
    def test_reused_receipt(self):
        rows=observations("a",1)+observations("b",20)
        rows[-1]=replace(rows[-1],receipt_digest=rows[0].receipt_digest)
        with self.assertRaisesRegex(ValueError,"duplicate_evidence"):
            rank(["a","b"],CASES,D,rows)
    def test_wrong_suite(self):
        rows=observations("a",1)
        rows[0]=replace(rows[0],suite_digest="b"*64)
        with self.assertRaisesRegex(ValueError,"out_of_scope"):
            rank(["a"],CASES,D,rows)
    def test_reject_numeric_boolean(self):
        rows=observations("a",1)
        rows[0]=replace(rows[0],passed=1)
        with self.assertRaisesRegex(ValueError,"invalid_measurement"):
            rank(["a"],CASES,D,rows)
    def test_minimum_sample(self):
        with self.assertRaisesRegex(ValueError,"insufficient_frozen_cases"):
            rank(["a"],CASES[:2],D,[])
    def test_approved_experience_only(self):
        rows=[Lesson("l1","coding","p1",D,True),Lesson("l2","coding","p2",D,False),
              Lesson("l3","coding","p3","b"*64,True),Lesson("l4","other","p4",D,True)]
        self.assertEqual(approved_procedures(rows,"coding",{D}),["p1"])
    def test_fake_approval(self):
        with self.assertRaisesRegex(ValueError,"invalid_approval"):
            approved_procedures([Lesson("l1","coding","p1",D,"true")],"coding",{D})
    def test_duplicate_lesson(self):
        row=Lesson("l1","coding","p1",D,True)
        with self.assertRaisesRegex(ValueError,"duplicate_lesson"):
            approved_procedures([row,row],"coding",{D})

if __name__ == "__main__":
    unittest.main()
