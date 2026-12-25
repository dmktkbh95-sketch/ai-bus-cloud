import sys
import unittest
from pathlib import Path
from contextlib import nullcontext
from dataclasses import replace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from haru_merge_orchestrator import Evidence, on_event

class TestOrchestrator(unittest.TestCase):
    def test_gates(self):
        e = Evidence(35,"main","h","b","b","h","h",10,True,True,True,0,True)
        for patch, expected in [
            ({}, "verified_merge"),
            ({"tested_base":"old"}, "blocked_base"),
            ({"dependencies":(33,)}, "blocked_dependency"),
            ({"approved":False}, "blocked_evidence"),
            ({"tested_sha":"old"}, "blocked_evidence"),
            ({"tests":0}, "blocked_evidence"),
        ]:
            with self.subTest(patch=patch):
                item = replace(e, **patch)
                calls = []
                result = on_event(35, fetch=lambda _:item,
                    branch_lock=lambda _:nullcontext(), live_base=lambda _:"b",
                    dependency_merged=lambda _:False, admission=lambda _:True,
                    merge=lambda _:calls.append(1) or "receipt",
                    verify_merge=lambda *_:True, regression=lambda _:True)
                self.assertEqual(result, expected)
                self.assertEqual(len(calls), int(expected=="verified_merge"))

if __name__ == "__main__":
    unittest.main()
