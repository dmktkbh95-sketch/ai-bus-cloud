import unittest
from free_review import review
class TestFreeReview(unittest.TestCase):
    env={"OPENROUTER_API_KEY":"fake-key","OPENROUTER_MODEL":"x/y:free"}
    def gate(self,*args): return {"auth_verified":True,"model_found":True,"catalog_zero_text_price":True,"free_quota_fields":{"remaining":1}}
    def test_paid_model_blocked(self):
        r=review(dict(self.env,OPENROUTER_MODEL="x/y"),self.gate,lambda *a:self.fail("unexpected call"))
        self.assertEqual(r["inference_calls"],0)
    def test_unknown_quota_blocked(self):
        r=review(self.env,lambda *a:{},lambda *a:self.fail("unexpected call"))
        self.assertEqual(r["inference_calls"],0)
    def test_free_review(self):
        def transport(url,headers,body,timeout):
            self.assertFalse(body["provider"]["allow_fallbacks"])
            self.assertEqual(body["provider"]["max_price"],{"prompt":0,"completion":0,"request":0})
            return {"model":"x/y:free","choices":[{"message":{"content":"50% threshold"},"finish_reason":"stop"}],"usage":{"cost":0}}
        self.assertTrue(review(self.env,self.gate,transport)["ok"])
    def test_unknown_cost_not_verified(self):
        r=review(self.env,self.gate,lambda *a:{"choices":[{"message":{"content":"test"}}]})
        self.assertFalse(r["ok"])
