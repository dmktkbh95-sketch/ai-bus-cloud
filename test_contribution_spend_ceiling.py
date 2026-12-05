import unittest
from contribution_spend_ceiling import plan

class SpendCeilingTests(unittest.TestCase):
    def test_baseline_example(self):
        r=plan(3000000,1000000,4000,2000000,4000,500000)
        self.assertEqual(r["max_ad_spend_krw"],600000)
        self.assertEqual(r["headroom_krw"],100000)
        self.assertEqual(r["decision"],"WITHIN_SCENARIO_CEILING")
    def test_different_margins(self):
        r=plan(3000000,1000000,4000,2000000,3000,500000)
        self.assertEqual(r["max_ad_spend_krw"],400000)
        self.assertEqual(r["decision"],"ABOVE_SCENARIO_CEILING")
    def test_impossible(self):
        r=plan(1000,0,10000,500,10000,0)
        self.assertIsNone(r["max_ad_spend_krw"])
        self.assertEqual(r["decision"],"INFEASIBLE_EVEN_AT_ZERO_SPEND")
    def test_zero_is_valid(self):
        self.assertEqual(plan(1000,0,10000,1000,10000,0)["max_ad_spend_krw"],0)
    def test_fractional_won_rounds_down(self):
        r=plan(0,0,0,3,5000,2)
        self.assertEqual(r["max_ad_spend_krw"],1)
        self.assertEqual(r["decision"],"ABOVE_SCENARIO_CEILING")
    def test_loss_warning(self):
        self.assertTrue(plan(1000,900,1000,1000,1000,900)["baseline_loss_warning"])
    def test_invalid(self):
        for value in (-1, True, 1.2, "10"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                plan(value,0,0,0,0,0)
        with self.assertRaises(ValueError): plan(0,0,10001,0,0,0)
    def test_not_causal(self):
        self.assertEqual(plan(0,0,0,0,0,0)["incrementality"],"NOT_ESTABLISHED")
