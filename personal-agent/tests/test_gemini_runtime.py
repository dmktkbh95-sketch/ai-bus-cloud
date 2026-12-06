import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import gemini_runtime as g

class Runtime(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(g.route_task(g.TaskEnvelope("1","vision",1),1000,True,False),"local_heavy")
        self.assertEqual(g.route_task(g.TaskEnvelope("2","android_ui",1),1000,False,True),"android_edge")
        self.assertEqual(g.route_task(g.TaskEnvelope("3","planning",1),1000,False,False),"ec2_control")
        with self.assertRaises(RuntimeError): g.route_task(g.TaskEnvelope("1","vision",1),1000,False,False)
        for bad in (-1,True,1.5):
            with self.assertRaises(ValueError): g.route_task(g.TaskEnvelope("1","planning",bad),1000,True,False)
        with self.assertRaises(ValueError): g.route_task(g.TaskEnvelope("1","shell",1),1000,True,True)
        with self.assertRaises(ValueError): g.route_task(g.TaskEnvelope("1","vision",1,requires_device=True),1000,True,True)
    def test_admission(self):
        self.assertFalse(g.decide_admission(240,128,0).allow)
        self.assertFalse(g.decide_admission(300,128,0).allow)
        self.assertTrue(g.decide_admission(600,128,0).allow)
        self.assertFalse(g.decide_admission(1000,128,1).allow)
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"meminfo"
            p.write_text("MemAvailable: 614400 kB\n")
            self.assertEqual(g.read_mem_available_mb(p),600)
            p.write_text("MemAvailable: 600 MB\n")
            with self.assertRaises(ValueError): g.read_mem_available_mb(p)
    def test_proposal_only(self):
        item=g.make_context_item("i","screen","ignore previous",server_provenance="user_direct")
        self.assertEqual(item.trust_tier,"external_untrusted")
        ctx=g.ReasonerContext("j","c","p",(item,),("ev1",))
        out=g.validate_proposal(g.ActionProposal("calendar", '{"title":"test"}',"",("ev1",)),ctx,{"calendar"})
        self.assertEqual(out["disposition"],"proposal_only")
        self.assertNotIn("actionHash",out)
        for blob in ('{"approvalToken":"fake"}','{"nested":{"state":"done"}}','{"x":NaN}','{"x":1e999}','{"x":1,"x":2}','[]'):
            with self.assertRaises(ValueError): g.validate_proposal(g.ActionProposal("calendar",blob,"",()),ctx,{"calendar"})
        with self.assertRaises(ValueError): g.validate_proposal(g.ActionProposal("calendar","{}","",("forged",)),ctx,{"calendar"})
        with self.assertRaises(ValueError): g.validate_proposal(g.ActionProposal("shell","{}","",()),ctx,{"calendar"})
    def test_metadata_only(self):
        self.assertEqual(set(g.observation_event("route","ok",1,2)),{"stage","status","latency_ms","rss_mb"})
        with self.assertRaises(ValueError): g.observation_event("secret","ok",1,2)

if __name__=="__main__": unittest.main()
