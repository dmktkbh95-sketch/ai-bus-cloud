import unittest
from model_free_gate import admit_openrouter, generation_evidence

class FreeGateTests(unittest.TestCase):
    def setUp(self):
        self.row={"id":"x:free","pricing":{"prompt":"0","completion":"0"}}
    def test_explicit_approval(self):
        self.assertIsNone(admit_openrouter(self.row,set()))
        self.assertTrue(admit_openrouter(self.row,{"x:free"}).free_verified)
    def test_nonzero(self):
        self.row["pricing"]["request"]="0.01"
        self.assertIsNone(admit_openrouter(self.row,{"x:free"}))
    def test_missing_price(self):
        del self.row["pricing"]["completion"]
        self.assertIsNone(admit_openrouter(self.row,{"x:free"}))
    def test_nonfinite(self):
        self.row["pricing"]["prompt"]="NaN"
        self.assertIsNone(admit_openrouter(self.row,{"x:free"}))
    def test_generation(self):
        p={"model":"x:free","choices":[{"message":{"role":"assistant","content":"OK"}}]}
        self.assertTrue(generation_evidence("x:free",200,p))
        self.assertFalse(generation_evidence("y:free",200,p))
        p["choices"][0]["message"]["content"]=""
        self.assertFalse(generation_evidence("x:free",200,p))
