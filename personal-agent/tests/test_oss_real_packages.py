import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from oss_collaboration import rank_approved, collaborate, local_collaborate
from oss_memory_rank import rank

class RealOSS(unittest.TestCase):
    def test_qdrant_actual_retrieval(self):
        items=[{"id":1,"body":"apple orange","consent":1},
               {"id":2,"body":"HARU document analysis","consent":1}]
        self.assertEqual([x["id"] for x in rank_approved(items,"HARU document analysis")],[2,1])
        with patch.dict(os.environ,{"HARU_OSS_MEMORY_RANK":"1","HARU_OSS_MEMORY_BACKEND":"qdrant"}):
            self.assertEqual([x["id"] for x in rank(items,"HARU document analysis")],[2,1])
    def test_unapproved_blocked(self):
        with self.assertRaises(ValueError):
            rank_approved([{"id":1,"body":"secret","consent":0}],"secret")
    def test_real_graph_handoff(self):
        calls=[]
        def plan(task):
            calls.append(("planner",task))
            return "draft"
        def review(task,draft):
            calls.append(("reviewer",task,draft))
            return "review"
        self.assertEqual(collaborate("fixture",plan,review),
                         {"draft":"draft","review":"review","effects_executed":False})
        self.assertEqual(calls,[("planner","fixture"),("reviewer","fixture","draft")])
    def test_local_disabled(self):
        with patch.dict(os.environ,{"HARU_OSS_COLLABORATION":"0"}):
            with self.assertRaises(ValueError): local_collaborate("fixture")
    def test_failure_no_review(self):
        def fail(task): raise RuntimeError("failed")
        with self.assertRaises(RuntimeError):
            collaborate("fixture",fail,lambda *a:self.fail("review must not run"))

if __name__=="__main__": unittest.main()
