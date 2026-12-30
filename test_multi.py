import tempfile,unittest
from pathlib import Path
from lab import JobStore,Conflict
class MultiQueueTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=JobStore(Path(self.tmp.name)/"db")
 def tearDown(self):self.tmp.cleanup()
 def test_gemini_only_does_not_accept_multi(self):
  self.store.claim_live()
  self.assertFalse(self.store.live_available("multi"))
  with self.assertRaises(Conflict):self.store.submit("req","task","multi")
 def test_both_provider_results_and_fencing(self):
  self.store.claim_live(["gemini","chatgpt"])
  self.assertTrue(self.store.live_available("multi"))
  j=self.store.submit("req","synthetic task","multi")
  self.assertIsNone(self.store.claim_live(["gemini"]))
  claim=self.store.claim_live(["gemini","chatgpt"])
  self.assertEqual(claim["kind"],"multi")
  results=[{"provider":"gemini","status":"DONE","text":"Gemini plan"},{"provider":"chatgpt","status":"DONE","text":"ChatGPT review"}]
  self.assertFalse(self.store.finish_multi(j["job_id"],"f"*32,results))
  self.assertTrue(self.store.finish_multi(j["job_id"],claim["execution_id"],results))
  done=self.store.get(j["job_id"])
  self.assertEqual(done["status"],"DONE")
  self.assertEqual(done["result"]["mode"],"MULTI_AGENT")
  self.assertEqual([r["provider"] for r in done["result"]["roles"]],["gemini","chatgpt"])
  self.assertFalse(self.store.finish_multi(j["job_id"],claim["execution_id"],results))
 def test_partial_not_done(self):
  self.store.claim_live(["gemini","chatgpt"])
  j=self.store.submit("partial","task","multi");c=self.store.claim_live(["gemini","chatgpt"])
  self.assertTrue(self.store.finish_multi(j["job_id"],c["execution_id"],[{"provider":"gemini","status":"DONE","text":"plan"},{"provider":"chatgpt","status":"FAILED"}]))
  row=self.store.get(j["job_id"]);self.assertEqual(row["status"],"PARTIAL");self.assertEqual(row["result"]["roles"][1]["status"],"FAILED")
 def test_no_duplicate_provider_or_false_complete(self):
  self.store.claim_live(["gemini","chatgpt"])
  j=self.store.submit("dup","task","multi");c=self.store.claim_live(["gemini","chatgpt"])
  with self.assertRaises(ValueError):self.store.finish_multi(j["job_id"],c["execution_id"],[{"provider":"gemini","status":"DONE","text":"one"},{"provider":"gemini","status":"DONE","text":"two"}])
  self.assertEqual(self.store.get(j["job_id"])["status"],"RUNNING")
