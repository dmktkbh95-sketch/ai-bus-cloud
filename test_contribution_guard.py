import unittest
from decimal import Decimal
from contribution_guard import compare

class ContributionTests(unittest.TestCase):
    def scenario(self, margin=None):
        return compare(3000000,1000000,2000000,500000,margin)
    def test_missing_margin(self):
        r=self.scenario()
        self.assertEqual(r["old_roas_multiple"],"3")
        self.assertEqual(r["new_roas_multiple"],"4")
        self.assertEqual(r["break_even_margin"],"0.5")
        self.assertEqual(r["decision"],"MARGIN_REQUIRED")
    def test_40_percent(self):
        r=self.scenario("0.4")
        self.assertEqual(Decimal(r["contribution_delta"]),100000)
        self.assertEqual(r["decision"],"NEW_HIGHER")
    def test_60_percent(self):
        r=self.scenario("0.6")
        self.assertEqual(Decimal(r["contribution_delta"]),-100000)
        self.assertEqual(r["decision"],"OLD_HIGHER")
    def test_tie(self):
        self.assertEqual(self.scenario("0.5")["decision"],"TIE")
    def test_no_ad_decision(self):
        self.assertEqual(self.scenario("0.4")["incremental_ad_decision"],"NOT_ESTABLISHED")
    def test_zero_spend_and_equal_revenue(self):
        r=compare(100,0,100,10,"0.5")
        self.assertIsNone(r["old_roas_multiple"])
        self.assertIsNone(r["break_even_margin"])
        self.assertEqual(r["decision"],"OLD_HIGHER")
    def test_bad_values(self):
        for m in ("1.01","-0.1","NaN","Infinity"):
            with self.assertRaises(ValueError):
                self.scenario(m)
        with self.assertRaises(ValueError):
            compare(-1,1,1,1)

if __name__=="__main__":
    unittest.main()
