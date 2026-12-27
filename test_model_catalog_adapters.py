import unittest
from model_catalog_adapters import discover

class CatalogTests(unittest.TestCase):
    def test_missing_key(self):
        self.assertEqual(discover("groq",transport=lambda *a:self.fail())["status"],"auth_required")
    def test_groq(self):
        def fake(url,headers):
            self.assertEqual(url,"https://api.groq.com/openai/v1/models")
            self.assertEqual(headers["Authorization"],"Bearer fake")
            return 200,{"data":[{"id":"a"},{"id":"a"}]}
        result=discover("groq","fake",transport=fake)
        self.assertEqual(len(result["routes"]),1)
        self.assertFalse(result["routes"][0].free_verified)
    def test_gemini(self):
        result=discover("gemini","fake",transport=lambda *a:(200,{"models":[{"name":"models/a","supportedGenerationMethods":["generateContent"]}],"nextPageToken":"next"}))
        self.assertEqual(result["routes"][0].model,"a")
        self.assertTrue(result["pagination_pending"])
    def test_failure(self):
        self.assertEqual(discover("nvidia","fake",transport=lambda *a:(429,{}))["status"],"http_429")
    def test_public_catalog(self):
        self.assertEqual(discover("openrouter",transport=lambda *a:(200,{"data":[{"id":"a"}]}))["status"],"catalog_received")
