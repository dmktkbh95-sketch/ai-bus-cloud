import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from oss_browser_worker import origin, browse, signup_preview
from oss_aider_adapter import AiderGenerate, make_aider_request
from budgeted_model_patch import ModelRoute

class OSSReuseTests(unittest.TestCase):
    def test_browser_rejects_unsafe_origins(self):
        for url in ("http://example.com", "https://127.0.0.1", "https://u:p@example.com",
                    "https://localhost", "https://example.com:444", "https://a.local"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                origin(url)

    def test_bounded_browse_never_follows_account_or_cross_origin_links(self):
        def snapshot(html, url):
            return {"url":url, "externalActionPerformed":False, "links":[
                {"url":"https://example.com/about"}, {"url":"https://example.com/logout"},
                {"url":"https://evil.example/about"}, {"url":"https://example.com/help?x=1"}]}
        fetch=Mock(return_value="<html></html>")
        out=browse("https://example.com", ["https://example.com"], fetch, inspect=snapshot)
        self.assertEqual([p["url"] for p in out["pages"]], ["https://example.com","https://example.com/about"])
        self.assertEqual(fetch.call_count,2)
        self.assertFalse(out["formSubmissionAuthorized"])

    def test_signup_preview_is_not_permission(self):
        snap={"url":"https://example.com/signup","forms":[{"action":"https://example.com/register",
            "method":"post","fields":[{"name":"email","type":"email"}]}]}
        p=signup_preview(snap,0)
        self.assertFalse(p["submitted"])
        self.assertFalse(p["executionAuthorized"])
        self.assertEqual(len(p["planDigest"]),64)
        snap["forms"][0]["action"]="https://other.example/register"
        with self.assertRaises(ValueError):
            signup_preview(snap,0)

    def test_aider_preserves_free_and_file_scope(self):
        route=ModelRoute("ollama","qwen2.5-coder:7b",0)
        task={"paths":["a.py"],"text":"Improve code"}
        req=make_aider_request(route,task,{"a.py":"x=1"})
        self.assertIn("--no-auto-commits",req["argv"])
        self.assertIn("--no-analytics",req["argv"])
        self.assertFalse(req["credentialsAllowed"])
        with self.assertRaises(ValueError):
            make_aider_request(ModelRoute("openai","gpt",0),task,{"a.py":"x=1"})
        with self.assertRaises(ValueError):
            make_aider_request(route,{"paths":[".git/x.py"],"text":"x"},{".git/x.py":""})

    def test_aider_requires_actual_host_receipt_and_exact_output_scope(self):
        route=ModelRoute("ollama","local",0)
        task={"paths":["a.py"],"text":"Improve code"}
        launch=Mock(return_value={"exit_code":0,"sandbox_verified":True,"call_id":"r",
            "files":{"a.py":"x=2"},"response_id":"fixture"})
        adapter=AiderGenerate(launch)
        self.assertEqual(adapter("r",route,task,{"a.py":"x=1"}).files,{"a.py":"x=2"})
        launch.return_value["sandbox_verified"]=False
        with self.assertRaises(RuntimeError):
            adapter("r",route,task,{"a.py":"x=1"})
        launch.return_value["sandbox_verified"]=True
        launch.return_value["files"]["b.py"]="y=3"
        with self.assertRaises(ValueError):
            adapter("r",route,task,{"a.py":"x=1"})

if __name__=="__main__":
    unittest.main()
