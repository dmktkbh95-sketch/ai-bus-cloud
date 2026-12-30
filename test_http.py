import base64,json, tempfile, threading, urllib.request, urllib.error, unittest, time
from pathlib import Path
from server import make_server
from lab import JobStore,Worker,MockAdapter
class HTTPTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.store=JobStore(Path(self.tmp.name)/"db")
  self.server=make_server(self.store, "test-local-token-1234","test-internal-tok-123",port=0)
  self.th=threading.Thread(target=self.server.serve_forever,daemon=True); self.th.start()
  self.base=f"http://127.0.0.1:{self.server.server_port}"
  self.auth="Basic "+base64.b64encode(b"haru:test-local-token-1234").decode()
 def tearDown(self):
  self.server.shutdown();self.server.server_close();self.th.join();self.tmp.cleanup()
 def call(self,path,body=None,headers=None):
  req=urllib.request.Request(self.base+path, data=None if body is None else json.dumps(body).encode(),headers=dict({"Content-Type":"application/json"},**(headers or {})))
  try:
   with urllib.request.urlopen(req,timeout=3) as r: return r.status,r.read()
  except urllib.error.HTTPError as e:return e.code,e.read()
 def test_auth_and_job(self):
  self.assertEqual(self.call("/")[0],401)
  self.assertEqual(self.call("/api/chat",{"request_id":"x","prompt":"hi"})[0],401)
  status,raw=self.call("/api/chat",{"request_id":"x","prompt":"hi"},{"Authorization":self.auth})
  self.assertEqual(status,202); job=json.loads(raw)
  self.assertEqual(job["status"],"QUEUED")
  Worker(self.store,MockAdapter()).step()
  status,raw=self.call("/api/jobs/"+job["job_id"],headers={"Authorization":self.auth})
  self.assertEqual(status,200); self.assertEqual(json.loads(raw)["status"],"DONE")
  self.assertEqual(self.call("/api/jobs/"+job["job_id"])[0],401)
 def test_internal_auth_and_cross_origin(self):
  body={"request_id":"y","prompt":"hello","kind":"complex"}
  self.assertEqual(self.call("/internal/enqueue",body,{"Authorization":self.auth})[0],401)
  self.assertEqual(self.call("/internal/enqueue",body,{"X-HARU-INTERNAL":"test-internal-tok-123"})[0],202)
  self.assertEqual(self.call("/api/chat",body,{"Authorization":self.auth,"Origin":"https://evil.example"})[0],403)
 def test_mobile_page(self):
  status,raw=self.call("/",headers={"Authorization":self.auth})
  self.assertEqual(status,200)
  self.assertIn(b"viewport",raw);self.assertIn(b"MOCK",raw)
 def test_workflow_no_secret(self):
  w=json.loads(Path(__file__).with_name("n8n-workflow.json").read_text())
  self.assertFalse(w["active"])
  self.assertIn("headerAuth",json.dumps(w));self.assertIn("127.0.0.1",json.dumps(w))
  self.assertIn("haru-lab-submit",json.dumps(w))
