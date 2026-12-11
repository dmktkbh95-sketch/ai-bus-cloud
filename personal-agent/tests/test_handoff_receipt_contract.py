import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from handoff_receipt_contract import handoff_receipt


class HandoffReceiptContract(unittest.TestCase):
    def test_acknowledgment_is_bound_to_task_and_version(self):
        self.assertEqual(handoff_receipt('UX-13-1', 2, True),
                         {'task_id': 'UX-13-1', 'version': 2, 'accepted': True})
        self.assertIs(handoff_receipt('UX-13-1', 1, False)['accepted'], False)

    def test_invalid_handoff_cannot_create_a_receipt(self):
        for call in (('', 1, True), ('  ', 1, True), ('task', 0, True),
                     ('task', True, True), ('task', 1, 'accepted')):
            with self.subTest(call=call), self.assertRaises(ValueError):
                handoff_receipt(*call)
