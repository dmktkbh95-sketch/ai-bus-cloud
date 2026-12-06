import os
import json
import sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"server"))
import providers
import oss_memory_rank

class Handler(BaseHTTPRequestHandler):
    response = {"choices":[{"finish_reason":"stop","message":{"content":"HARU"}}]}
    seen = []
    def log_message(self,*args): pass
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).seen.append((self.path,json.loads(raw)))
        data = json.dumps(type(self).response).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

class RuntimeIntegration(unittest.TestCase):
    def setUp(self):
        self.http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=Thread(target=self.http.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.thread.join,2)
        self.addCleanup(self.http.shutdown)
        self.env={"HARU_OSS_LOCAL_ENGINE":"llama_cpp","HARU_OSS_LOCAL_EGRESS_BLOCKED":"1",
                  "HARU_OSS_LOCAL_PORT":str(self.http.server_port),"HARU_OSS_LOCAL_MODEL":"local-model"}
        Handler.seen=[]
        Handler.response={"choices":[{"finish_reason":"stop","message":{"content":"HARU"}}]}
        self.context={"system":"test-system","messages":[{"role":"user","content":"test-message"}]}
    def test_engines_actual_http(self):
        for engine in ("llama_cpp","vllm","mlx_lm"):
            with self.subTest(engine=engine), patch.dict(os.environ,dict(self.env,HARU_OSS_LOCAL_ENGINE=engine)):
                r=providers.chat(self.context,provider=engine)
                self.assertEqual((r["reply"],r["provider"],r["external"]),("HARU",engine,False))
                events=list(providers.stream_chat(self.context,provider=engine))
                self.assertEqual([x[0] for x in events],["meta","delta","done"])
                path,payload=Handler.seen[-1]
                self.assertEqual(path,"/v1/chat/completions")
                self.assertEqual(payload["messages"][0]["content"],"test-system")
                self.assertEqual(payload["model"],"local-model")
    def test_reject_disabled_and_mismatch(self):
        with patch.dict(os.environ,dict(self.env,HARU_OSS_LOCAL_EGRESS_BLOCKED="0")):
            with self.assertRaises(providers.ProviderError): providers.chat(self.context,provider="llama_cpp")
        with patch.dict(os.environ,self.env):
            with self.assertRaises(providers.ProviderError): providers.chat(self.context,provider="llama_cpp",model="other")
        self.assertEqual(Handler.seen,[])
    def test_incomplete_no_success(self):
        Handler.response={"choices":[{"finish_reason":"length","message":{"content":"partial"}}]}
        with patch.dict(os.environ,self.env):
            with self.assertRaises(providers.ProviderError): list(providers.stream_chat(self.context,provider="llama_cpp"))
    def test_strict_model(self):
        with patch.dict(os.environ,{"HARU_REQUIRE_CONFIGURED_MODEL":"1","OLLAMA_MODEL":"qwen:14b"}), patch.object(providers,"ollama_status",return_value={"reachable":True,"models":["small"]}):
            with self.assertRaises(providers.ProviderError) as e: providers.choose()
            self.assertEqual(e.exception.code,providers.MODEL_NOT_INSTALLED_CODE)
    def test_memory_rank_no_scope_expansion(self):
        items=[{"id":1,"body":"apples"},{"id":2,"body":"HARU document extraction"}]
        with patch.dict(os.environ,{"HARU_OSS_MEMORY_RANK":"1"}):
            self.assertEqual([i["id"] for i in oss_memory_rank.rank(items,"HARU document extraction")],[2,1])
        with patch.dict(os.environ,{"HARU_OSS_MEMORY_RANK":"0"}):
            self.assertEqual(oss_memory_rank.rank(items,"HARU"),items)

if __name__=="__main__":
    unittest.main()
