import unittest
from model_onboard import Route, inventory, verify_batch, confirmed_unique

class OnboardingTests(unittest.TestCase):
    def test_catalog_dedup(self):
        self.assertEqual(len(inventory("groq",[{"id":"a"},{"id":"a"},{}])),1)
    def test_no_approval_no_call(self):
        self.assertEqual(verify_batch([Route("p","m","c",True)],lambda r: self.fail()),[])
    def test_unknown_price_no_call(self):
        self.assertEqual(verify_batch([Route("p","m")],lambda r: self.fail(),approved=True),[])
    def test_dedup_identity(self):
        routes=[Route("p","m","c",True),Route("q","n","c",True),Route("q","x","",True)]
        self.assertEqual(confirmed_unique(verify_batch(routes,lambda r:200,approved=True)),1)
    def test_rate_limit(self):
        self.assertEqual(verify_batch([Route("p","m","c",True)],lambda r:429,approved=True)[0]["outcome"],"rate_limited")
    def test_limit(self):
        self.assertEqual(len(verify_batch([Route("p",str(i),"",True) for i in range(5)],lambda r:200,approved=True,limit=2)),2)
    def test_transport_failure(self):
        def fail(r): raise RuntimeError("secret")
        self.assertEqual(verify_batch([Route("p","m","c",True)],fail,approved=True)[0]["outcome"],"transport_failed")

if __name__ == "__main__":
    unittest.main()
