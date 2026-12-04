import unittest
from first_sale_gate import evaluate

class FirstSaleTest(unittest.TestCase):
    def test_unknown_not_zero(self):
        r = evaluate({})
        self.assertIsNone(r["first_paid_order"])
        self.assertIsNone(r["net_before_unrecorded_tax_krw"])
        self.assertEqual(r["next_action"], "verify_purchase_link")

    def test_listing_precedes_promotion(self):
        self.assertEqual(evaluate({"purchase_available": False, "qualified_visits": 25, "paid_orders": 0})["next_action"], "verify_purchase_link")

    def test_traffic_boundary(self):
        for v, action in [(24, "improve_qualified_traffic"), (25, "review_offer_and_checkout")]:
            self.assertEqual(evaluate({"purchase_available": True, "qualified_visits": v, "paid_orders": 0})["next_action"], action)

    def test_paid_order_not_settlement(self):
        r = evaluate({"purchase_available": True, "paid_orders": 1, "gross_krw": 9900})
        self.assertTrue(r["first_paid_order"])
        self.assertFalse(r["settlement_verified"])
        self.assertIsNone(r["net_before_unrecorded_tax_krw"])

    def test_synthetic_net(self):
        r = evaluate({"purchase_available": True, "paid_orders": 1, "gross_krw": 9900, "refund_krw": 0, "platform_fee_krw": 990, "additional_cost_krw": 0})
        self.assertEqual(r["net_before_unrecorded_tax_krw"], 8910)

    def test_explicit_zero(self):
        r = evaluate({"paid_orders": 0, "gross_krw": 0, "refund_krw": 0, "platform_fee_krw": 0, "additional_cost_krw": 0})
        self.assertIs(r["first_paid_order"], False)
        self.assertEqual(r["net_before_unrecorded_tax_krw"], 0)

    def test_invalid(self):
        for row in ({"paid_orders": True}, {"paid_orders": -1}, {"gross_krw": 10, "refund_krw": 20}, {"paid_orders": 0, "gross_krw": 10}):
            with self.assertRaises(ValueError):
                evaluate(row)
