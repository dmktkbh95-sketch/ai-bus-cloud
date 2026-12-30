import tempfile, unittest, time
from pathlib import Path
from lab import JobStore, Worker, MockAdapter, Conflict

class LiveQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = JobStore(Path(self.tmp.name)/"db")
    def tearDown(self): self.tmp.cleanup()
    def test_offline_rejects_live_but_keeps_mock(self):
        with self.assertRaises(Conflict):
            self.store.submit("offline","task","gemini")
        job=self.store.submit("mock","task","simple")
        self.assertTrue(Worker(self.store,MockAdapter()).step())
        self.assertEqual(self.store.get(job["job_id"])["result"]["mode"],"MOCK")
    def test_live_only_claim_fenced_completion(self):
        self.assertIsNone(self.store.claim_live())
        task=self.store.submit("live","Review this business plan","gemini")
        self.assertIsNone(self.store.claim())
        claim=self.store.claim_live()
        self.assertEqual(claim["job_id"],task["job_id"])
        self.assertFalse(self.store.finish_live(claim["job_id"],"f"*32,"bad"))
        self.assertTrue(self.store.finish_live(claim["job_id"],claim["execution_id"],"Result"))
        done=self.store.get(task["job_id"])
        self.assertEqual(done["status"],"DONE")
        self.assertEqual(done["result"]["mode"],"GEMINI_AGENT")
        self.assertEqual(done["result"]["roles"][0]["text"],"Result")
        self.assertEqual(len(done["result_digest"]),64)
        self.assertFalse(self.store.finish_live(claim["job_id"],claim["execution_id"],"Replay"))
    def test_cancel_fences_live_result(self):
        self.store.claim_live()
        task=self.store.submit("live","task","gemini")
        claim=self.store.claim_live()
        self.store.cancel(task["job_id"])
        self.assertFalse(self.store.finish_live(claim["job_id"],claim["execution_id"],"late"))
    def test_live_queue_bound_and_expiry(self):
        self.store.claim_live()
        task=self.store.submit("live","task","gemini")
        with self.assertRaises(Conflict):
            self.store.submit("live2","task2","gemini")
        self.assertEqual(self.store.submit("live","task","gemini")["job_id"],task["job_id"])
        claim=self.store.claim_live()
        self.assertTrue(self.store.fail_live(claim["job_id"],claim["execution_id"]))
        self.assertEqual(self.store.get(task["job_id"])["status"],"FAILED")
        self.assertIsNone(self.store.claim_live())

import json, urllib.request, urllib.error, threading, base64
from server import make_server
from gateway import build
class LiveGatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=JobStore(Path(self.tmp.name)/"db")
        self.lab=make_server(self.store,"lab-token-123456789", "internal-token-123456",port=0)
        self.ready=threading.Event(); self.ready.set()
        self.edge="e"*40; self.runner="r"*40
        self.gateway=build(0,self.edge,"lab-token-123456789",self.ready,runner_token=self.runner,internal_token="internal-token-123456",lab_port=self.lab.server_port,bind_host="127.0.0.1")
        self.base=f"http://127.0.0.1:{self.gateway.server_port}"
        for server in (self.lab,self.gateway): threading.Thread(target=server.serve_forever,daemon=True).start()
    def tearDown(self):
        for server in (self.gateway,self.lab): server.shutdown(); server.server_close()
        self.tmp.cleanup()
    def call(self,path,token,body=None):
        req=urllib.request.Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
        try:
            with urllib.request.urlopen(req,timeout=3) as result: return result.status,json.load(result)
        except urllib.error.HTTPError as err: return err.code,json.load(err)
    def test_token_isolation_and_end_to_end(self):
        self.assertEqual(self.call("/runner/claim",self.edge,{})[0],401)
        self.assertEqual(self.call("/api/health",self.runner)[0],401)
        self.assertEqual(self.call("/runner/claim",self.runner,{}),(200,{"job":None}))
        self.assertTrue(self.call("/api/health",self.edge)[1]["gemini_available"])
        code,job=self.call("/api/chat",self.edge,{"request_id":"req","prompt":"Simplify a task plan","kind":"gemini"})
        self.assertEqual(code,202)
        code,claim=self.call("/runner/claim",self.runner,{})
        self.assertEqual(code,200)
        payload={"job_id":claim["job"]["job_id"],"execution_id":claim["job"]["execution_id"],"text":"An actual review"}
        self.assertEqual(self.call("/runner/finish",self.runner,payload)[0],200)
        self.assertEqual(self.call("/runner/finish",self.runner,payload)[0],409)
        code,done=self.call("/api/jobs/"+job["job_id"],self.edge)
        self.assertEqual(done["result"]["mode"],"GEMINI_AGENT")
