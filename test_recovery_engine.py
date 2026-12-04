import unittest
from recovery_engine import diagnose,select,verified_completion,read
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.s=read("RECOVERY_STATE.json");self.d=read("dashboard/discussions.json");self.snap=read("dashboard/snapshot.json")
    def test_previous_failure_not_success(self):
        self.assertFalse(verified_completion(self.s["last_run"]))
    def test_all_evidence_required(self):
        x={"artifact_verified":True,"readback_verified":True,"validation_passed":True,"artifact_url":"https://example.com"}
        self.assertTrue(verified_completion(x))
        for k in ("artifact_verified","readback_verified","validation_passed"):
            self.assertFalse(verified_completion(dict(x,**{k:False})))
    def test_recovery_route(self):
        x=diagnose(self.s,self.d,self.snap);self.assertFalse(x["worker_verified"]);self.assertFalse(x["incidents"][0]["retry_allowed"]);self.assertIsNotNone(x["selected"])
    def test_no_repeat(self):
        self.s["completed_task_ids"]=["REC-01"];self.assertNotEqual(select(self.s,self.d)["id"],"REC-01")
    def test_max_active(self):
        self.s["active_task_ids"]=["x","y"];self.assertIsNone(select(self.s,self.d))
    def test_cost_and_dependency_gate(self):
        self.s["candidates"]=[dict(self.s["candidates"][0],cost_krw=1),dict(self.s["candidates"][1],dependency="mac")]
        self.assertIsNone(select(self.s,self.d))
    def test_unknown_action(self):
        self.s["candidates"]=[dict(self.s["candidates"][0],action="shell")]
        self.assertIsNone(select(self.s,self.d))
    def test_idle_priority(self):
        pick=select(self.s,self.d);self.assertEqual(pick["team"],"AI AUTOMATION")
