import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import app

class TestPersonaHTTP(unittest.TestCase):
    origin = "https://haru-test.example"
    token = "local-fixture-token"
    path = "/api/persona"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "test.db"
        env = patch.dict(os.environ, {"HARU_DB":str(db),"HARU_TOKEN":self.token,"HARU_ORIGINS":self.origin})
        env.start()
        self.addCleanup(env.stop)
        dbpatch = patch.object(app,"DB_PATH",db)
        dbpatch.start()
        self.addCleanup(dbpatch.stop)
        app.init_db()
        self.server = ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(5)

    def request(self,method,headers=None,payload=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.server.server_address[1],timeout=5)
        try:
            h=dict(headers or {})
            body=None
            if payload is not None:
                h["Content-Type"]="application/json"
                body=json.dumps(payload).encode()
            conn.request(method,self.path,body=body,headers=h)
            r=conn.getresponse()
            return r.status,{k.lower():v for k,v in r.getheaders()},r.read()
        finally:
            conn.close()

    def persona(self):
        status,_,raw=self.request("GET",{"X-Haru-Token":self.token})
        self.assertEqual(status,200)
        data=json.loads(raw)
        self.assertIs(data["ok"],True)
        return data["persona"]

    def test_allowed_preflight(self):
        status,h,_=self.request("OPTIONS",{"Origin":self.origin,"Access-Control-Request-Method":"PUT","Access-Control-Request-Headers":"authorization, content-type"})
        self.assertEqual(status,204)
        self.assertEqual(h.get("access-control-allow-origin"),self.origin)
        self.assertIn("PUT",[x.strip() for x in h["access-control-allow-methods"].split(",")])
        self.assertTrue({"authorization","content-type"} <= {x.strip().lower() for x in h["access-control-allow-headers"].split(",")})
        self.assertEqual(h.get("access-control-max-age"),"600")

    def test_disallowed_preflight(self):
        status,h,_=self.request("OPTIONS",{"Origin":"https://blocked.invalid","Access-Control-Request-Method":"PUT"})
        self.assertEqual(status,403)
        self.assertNotIn("access-control-allow-origin",h)

    def test_put_and_failed_requests_preserve_state(self):
        before=self.persona()
        status,h,_=self.request("PUT",{"Origin":self.origin,"X-Haru-Token":self.token},{"body":"test persona","theme":"dark"})
        self.assertEqual(status,200)
        self.assertEqual(h.get("access-control-allow-origin"),self.origin)
        saved=self.persona()
        self.assertEqual(saved["body"],"test persona")
        self.assertEqual(saved["theme"],"dark")
        self.assertEqual(saved["version"],before["version"]+1)
        status,_,_=self.request("PUT",{"Origin":self.origin},{"body":"unauthorized","theme":"light"})
        self.assertEqual(status,401)
        self.assertEqual(self.persona(),saved)
        status,_,raw=self.request("PUT",{"Origin":self.origin,"Authorization":"Bearer "+self.token},{"body":"invalid","theme":"neon"})
        self.assertEqual(status,400)
        self.assertEqual(json.loads(raw).get("code"),"invalid_theme")
        self.assertEqual(self.persona(),saved)

    def test_bearer_and_theme_only_version(self):
        h={"Origin":self.origin,"Authorization":"Bearer "+self.token}
        status,_,_=self.request("PUT",h,{"body":"bearer persona","theme":"dark"})
        self.assertEqual(status,200)
        saved=self.persona()
        self.assertEqual(saved["body"],"bearer persona")
        status,_,_=self.request("PUT",h,{"theme":"system"})
        self.assertEqual(status,200)
        after=self.persona()
        self.assertEqual(after["theme"],"system")
        self.assertEqual(after["body"],saved["body"])
        self.assertEqual(after["version"],saved["version"])

if __name__=="__main__":
    unittest.main()
