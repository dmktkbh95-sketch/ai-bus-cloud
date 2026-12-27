from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from delivery_receipt_contract import normalize_delivery_status

class DeliveryReceiptContract(unittest.TestCase):
    def test_exact_observed_states_are_distinct(self):
        for status in ("submitted", "delivered", "failed", "unknown"):
            self.assertEqual(normalize_delivery_status(status), status)

    def test_silence_and_unrecognized_values_do_not_imply_delivery(self):
        for status in (None, "", False, {"sent": True}, "Delivered"):
            self.assertEqual(normalize_delivery_status(status), "unknown")

    def test_non_string_cannot_claim_delivery_by_equality(self):
        class ForgedStatus:
            def __eq__(self, other):
                raise AssertionError("non-string equality invoked")
        class ForgedString(str):
            pass
        for value in (ForgedStatus(), ForgedString("delivered"), [], 1, b"submitted"):
            with self.subTest(value_type=type(value).__name__):
                self.assertEqual(normalize_delivery_status(value), "unknown")

    def test_no_casefold_strip_or_inference(self):
        for status in (" delivered", "delivered ", "DELIVERED", "timeout", "sent", "queued"):
            self.assertEqual(normalize_delivery_status(status), "unknown")
