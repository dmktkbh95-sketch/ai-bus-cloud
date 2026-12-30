import unittest
from runner import build_prompt, extract_response, valid_endpoint
class RunnerTests(unittest.TestCase):
    def test_plan_only_prompt(self):
        prompt=build_prompt("Analyze campaign alternatives")
        self.assertIn("Analyze campaign alternatives",prompt)
        self.assertIn("Do not use tools",prompt)
        self.assertIn("plan",prompt.lower())
    def test_non_success_or_invalid_response_fail(self):
        for raw in ('{"status":"ERROR","response":"bad"}','{"status":"SUCCESS","response":""}', 'oops'):
            with self.assertRaises((ValueError,TypeError)):extract_response(raw)
        self.assertEqual(extract_response('{"status":"SUCCESS","response":"review"}'),"review")
    def test_endpoint_pinning(self):
        self.assertTrue(valid_endpoint("https://haru-n8n-mobile-lab-261230.onrender.com"))
        self.assertFalse(valid_endpoint("https://evil.example"))
        self.assertFalse(valid_endpoint("http://127.0.0.1:1234"))
        self.assertTrue(valid_endpoint("http://127.0.0.1:1234",local_test=True))
