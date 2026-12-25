import unittest
from tools.haru_throughput_gate import Job, admit, merge_ready

class GateTests(unittest.TestCase):
    def test_admission(self):
        job = Job("a", "integration", frozenset({"a.py"}), frozenset({"b"}), 10)
        args = dict(active_ids=set(), active_files=set(), completed_ids={"b"},
                    daily_spent=1990, monthly_spent=100, outstanding_reserved=0,
                    ledger_verified=True, available_slots=1)
        self.assertTrue(admit(job, **args))
        for patch in ({"active_files":{"a.py"}}, {"completed_ids":set()},
                      {"outstanding_reserved":1}, {"ledger_verified":False},
                      {"active_ids":{"a"}}, {"available_slots":0},
                      {"monthly_spent":29991}):
            self.assertFalse(admit(job, **(args | patch)))

    def test_invalid_admission_evidence_fails_closed(self):
        job = Job("a", "integration", frozenset({"a.py"}), frozenset(), 0)
        args = dict(active_ids=set(), active_files=set(), completed_ids=set(),
                    daily_spent=0, monthly_spent=0, outstanding_reserved=0,
                    ledger_verified=True, available_slots=1)
        for patch in ({"ledger_verified": 1}, {"ledger_verified": "false"},
                      {"ledger_verified": None}, {"available_slots": True},
                      {"available_slots": 1.0}, {"available_slots": None},
                      {"available_slots": "1"}, {"available_slots": float("nan")}):
            with self.subTest(patch=patch):
                self.assertFalse(admit(job, **(args | patch)))
        self.assertTrue(admit(job, **args))

    def test_merge(self):
        args = dict(head="a", tested_sha="a", reviewed_sha="a", tests_executed=1,
                    ci_passed=True, independent_review=True, protection_passed=True,
                    unresolved_threads=0, approved=True)
        self.assertTrue(merge_ready(**args))
        for patch in ({"tested_sha":"b"}, {"reviewed_sha":"b"},
                      {"tests_executed":0}, {"unresolved_threads":1},
                      {"approved":False}, {"independent_review":False}):
            self.assertFalse(merge_ready(**(args | patch)))

if __name__ == "__main__":
    unittest.main()
