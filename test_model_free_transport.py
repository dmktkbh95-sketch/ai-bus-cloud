import unittest
from model_free_transport import probe

class TransportTests(unittest.TestCase):
    row={"id":"x:free","pricing":{"prompt":"0","completion":"0"}}
    def test_default_blocked(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",reserve_free_quota=lambda *a:self.fail()),"blocked")
    def test_quota_blocked(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:False,transport=lambda *a:self.fail()),"quota_blocked")
    def test_verified(self):
        def fake(url,headers,body):
            self.assertFalse(body["provider"]["allow_fallbacks"])
            self.assertEqual(body["provider"]["max_price"],{"prompt":0,"completion":0})
            self.assertEqual(body["max_tokens"],8)
            return 200,{"model":"x:free","choices":[{"message":{"role":"assistant","content":"OK"}}]}
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:True,transport=fake),"generation_verified")
    def test_http_success_not_enough(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:True,transport=lambda *a:(200,{})),"unverified")
    def test_rate_limit(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:True,transport=lambda *a:(429,{})),"rate_limited")
