import json
import os
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from oss_native_agents import inspect, agent_fixture, memory_search, NativeError, FIXTURE_USER

class Handler(BaseHTTPRequestHandler):
    seen=[]
    def log_message(self,*args): pass
    def do_GET(self): self.respond()
    def do_POST(self): self.respond()
    def respond(self):
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))) if self.command=="POST" else None
        Handler.seen.append((self.command,self.path,body,self.headers.get("Authorization"),self.headers.get("X-API-Key")))
        payload={
            "/v1/models":{"data":[{"id":"local-fixture"}]},
            "/v1/agents/?limit=10":[{"id":"agent-fixture","blocks":[{"value":"private"}]}],
            "/openapi.json":{"paths":{"/conversations/search":{"get":{}},"/conversations":{"post":{}}}},
            "/memories?user_id="+FIXTURE_USER:{"results":[{"memory":"fixture"}]},
            "/search":{"results":[{"user_id":FIXTURE_USER,"memory":"fixture"}]},
            "/v1/chat/completions":{"choices":[{"finish_reason":"stop","message":{"content":"HARU"}}]},
        }.get(self.path)
        self.send_response(200 if payload is not None else 404)
        data=json.dumps(payload).encode()
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

class NativeTests(unittest.TestCase):
    def setUp(self):
        Handler.seen=[]
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join,2)
        self.addCleanup(self.server.shutdown)
        self.port=self.server.server_port
    def test_all_five_native_inspection(self):
        for name in ("OpenClaw","Hermes Agent","OpenHands","Letta","Mem0"):
            with self.subTest(name=name):
                result=inspect(name,self.port,isolated=True)
                self.assertIn(result["status"],("native_response_validated","native_schema_validated"))
                self.assertNotIn("private",json.dumps(result))
        self.assertEqual(len(Handler.seen),5)
        self.assertTrue(all(x[0]=="GET" for x in Handler.seen))
    def test_host_gates_before_network(self):
        with self.assertRaises(NativeError): inspect("OpenClaw",self.port)
        with self.assertRaises(NativeError): agent_fixture("OpenClaw",self.port,"local-fixture",isolated=True)
        with self.assertRaises(NativeError): memory_search(self.port)
        self.assertEqual(Handler.seen,[])
    def test_explicit_agent_turn(self):
        for name in ("OpenClaw","Hermes Agent"):
            self.assertTrue(agent_fixture(name,self.port,"local-fixture",isolated=True,allow_turn=True)["expected_word"])
        self.assertEqual([x[0] for x in Handler.seen],["GET","POST","GET","POST"])
    def test_unlisted_model_no_post(self):
        with self.assertRaises(NativeError): agent_fixture("OpenClaw",self.port,"other",isolated=True,allow_turn=True)
        self.assertEqual([x[0] for x in Handler.seen],["GET"])
    def test_memory_fixture_scope(self):
        with patch.dict(os.environ,{"HARU_MEM0_TOKEN":"fixture-key"}):
            self.assertEqual(memory_search(self.port,isolated=True)["fixture_count"],1)
        self.assertEqual(Handler.seen[0][2]["user_id"],FIXTURE_USER)
        self.assertEqual(Handler.seen[0][4],"fixture-key")
    def test_invalid_memory_scope(self):
        with self.assertRaises(NativeError):
            memory_search(self.port,isolated=True,call=lambda *a:{"results":[{"user_id":"another"}]})
    def test_unsupported_service(self):
        with self.assertRaises(NativeError): inspect("unknown",self.port,isolated=True)
        self.assertEqual(Handler.seen,[])

if __name__=="__main__": unittest.main()
