import unittest
from provider_check import check
class MetadataTests(unittest.TestCase):
    def test_no_key_no_request(self):
        self.assertFalse(check("claude",{},lambda *a:self.fail("unexpected request"))["auth_verified"])
    def test_claude_no_generation(self):
        def get(url,headers):
            self.assertTrue(url.endswith("/v1/models/test"))
            return 200,{"id":"test","secret":"fake"}
        r=check("claude",{"ANTHROPIC_API_KEY":"fake","ANTHROPIC_MODEL":"test"},get)
        self.assertTrue(r["model_found"])
        self.assertEqual(r["inference_calls"],0)
        self.assertNotIn("fake",str(r))
    def test_router_catalog(self):
        def get(url,headers):
            if url.endswith("/key"): return 200,{"data":{"free_model_daily_requests":{"remaining":2,"private":"x"}}}
            self.assertEqual(headers,{})
            return 200,{"data":[{"id":"x/y:free","pricing":{"prompt":"0","completion":"0"}}]}
        r=check("openrouter",{"OPENROUTER_API_KEY":"fake","OPENROUTER_MODEL":"x/y:free"},get)
        self.assertTrue(r["catalog_zero_text_price"])
        self.assertEqual(r["free_quota_fields"],{"remaining":2})
        self.assertFalse(r["generation_verified"])
