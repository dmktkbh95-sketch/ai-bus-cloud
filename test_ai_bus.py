import json
import unittest
import urllib.error
from unittest.mock import patch
import ai_bus

class BusTests(unittest.TestCase):
    def setUp(self):
        self.env = {prefix + suffix: val for prefix, _ in ai_bus.PROVIDERS.values()
                    for suffix, val in [("_API_KEY", prefix + "-fake-key"), ("_MODEL", "test-model")]}
        self.env["DEEPSEEK_MODEL"] = "deepseek-flash"
        self.calls = []

    def transport(self, url, headers, body, timeout):
        self.calls.append((url, headers, body))
        if "anthropic" in url:
            return {"content": [{"type": "text", "text": "Claude"}],
                    "usage": {"input_tokens": 10, "output_tokens": 3}}
        if "googleapis" in url:
            return {"candidates": [{"content": {"parts": [{"text": "Gemini"}]}}],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3}}
        return {"choices": [{"message": {"content": "Compatible"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3}}

    def test_all_adapters(self):
        report = ai_bus.run("test", list(ai_bus.PROVIDERS), env=self.env, transport=self.transport)
        self.assertEqual(len(self.calls), len(ai_bus.PROVIDERS))
        self.assertTrue(all(x["ok"] for x in report["results"]))
        self.assertTrue(all(x["usage"]["output_tokens"] == 3 for x in report["results"]))
        self.assertNotIn("fake-key", json.dumps(report))

    def test_deepseek_contract(self):
        r = ai_bus.call("deepseek", "synthetic", cap=32, env=self.env, transport=self.transport)
        self.assertTrue(r["ok"])
        url, headers, body = self.calls[0]
        self.assertEqual(url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(body["max_tokens"], 32)
        self.assertNotIn("max_completion_tokens", body)
        self.assertFalse(body["stream"])
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(ai_bus.call("deepseek","test",env=self.env)["error"],"direct_live_disabled_use_budgeted_pilot")
        def incomplete(*args):
            return {"choices":[{"message":{"content":"partial"},"finish_reason":"length"}]}
        self.assertFalse(ai_bus.call("deepseek","test",env=self.env,transport=incomplete)["ok"])

    def test_missing_key_never_calls(self):
        result = ai_bus.call("claude", "test", env={}, transport=self.transport)
        self.assertEqual(result["error"], "missing_key_or_model")
        self.assertEqual(self.calls, [])

    def test_judge_opt_in_and_dedup(self):
        result = ai_bus.run("test", ["claude", "claude", "gemini"], judge="groq",
                            env=self.env, transport=self.transport)
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(result["synthesis"]["ok"])

    def test_http_failure_isolated(self):
        def fail(url, headers, body, timeout):
            if "anthropic" in url:
                raise urllib.error.HTTPError(url, 429, "secret", {}, None)
            return self.transport(url, headers, body, timeout)
        result = ai_bus.run("test", ["claude", "gemini"], env=self.env, transport=fail)
        self.assertEqual(result["results"][0]["error"], "http_429")
        self.assertTrue(result["results"][1]["ok"])

    def test_secret_redaction(self):
        def echo(*args):
            return {"choices": [{"message": {"content": "GROQ-fake-key"}}]}
        self.assertEqual(ai_bus.call("groq", "test", env=self.env, transport=echo)["text"], "[REDACTED]")

    def test_default_transport_is_blocked(self):
        for p in ai_bus.PROVIDERS:
            result = ai_bus.call(p, "test", env=self.env)
            self.assertEqual(result["error"], "direct_live_disabled_use_budgeted_pilot")
            self.assertFalse(result["ok"])
        self.assertEqual(self.calls, [])

    def test_bounds(self):
        for kwargs in [{"cap": 2049}, {"timeout": 0}]:
            with self.assertRaises(ValueError):
                ai_bus.run("test", ["groq"], env=self.env, transport=self.transport, **kwargs)
        self.assertEqual(self.calls, [])

    def test_no_live_by_default(self):
        with patch("sys.argv", ["ai_bus.py", "--providers", "groq"]), self.assertRaises(SystemExit):
            ai_bus.main()

if __name__ == "__main__":
    unittest.main()
