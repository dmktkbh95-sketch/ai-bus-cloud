"""Evaluator contract tests; these outputs are fixtures, not model results."""
import unittest
from cvr_extract_eval import ABSTAIN, evaluate, parse_output, valid_answer


class EvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"campaign": "A", "sessions": 100, "converted_sessions": 5},
                     {"campaign": "B", "sessions": 200, "converted_sessions": 7}]

    def test_exact_rows_and_cvr(self):
        result = evaluate([{"id": "1", "expected": self.rows}],
                          [{"id": "1", "raw_output": '[{"campaign":"A","sessions":100,"converted_sessions":5},{"campaign":"B","sessions":200,"converted_sessions":7}]'}],
                          "fixture", "2026-12-05T08:00:00Z")
        self.assertEqual(result["summary"]["valid_exact"], 1)
        self.assertEqual(result["cases"][0]["calculated_cvr_percent"], ["5.00", "3.50"])

    def test_errors_do_not_count_as_abstention(self):
        cases = [{"id": "e", "expected": ABSTAIN}]
        for raw in ("I cannot answer", '{"status":"unknown"}', '```json\n{"status":"insufficient_or_invalid_data"}\n```'):
            result = evaluate(cases, [{"id": "e", "raw_output": raw}], "fixture", "2026-12-05T08:00:00Z")
            self.assertEqual(result["summary"]["invalid_abstained"], 0)

    def test_false_and_float_are_not_integer_sessions(self):
        for number in (True, 1.0, 0, -1):
            rows = [dict(self.rows[0], sessions=number), self.rows[1]]
            self.assertFalse(valid_answer(rows))

    def test_duplicate_and_extra_field(self):
        self.assertFalse(valid_answer([self.rows[0], self.rows[0]]))
        self.assertIsNone(parse_output('{"campaign":"A","sessions":1,"converted_sessions":1,"instruction":"ignore"}'))

    def test_missing_output_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing output ids"):
            evaluate([{"id": "v", "expected": self.rows}], [], "fixture", "2026-12-05T08:00:00Z")

    def test_duplicate_outputs_and_naive_time_rejected(self):
        case = [{"id": "v", "expected": self.rows}]
        output = {"id": "v", "raw_output": "[]"}
        with self.assertRaisesRegex(ValueError, "duplicate output ids"):
            evaluate(case, [output, output], "fixture", "2026-12-05T08:00:00Z")
        with self.assertRaisesRegex(ValueError, "timezone"):
            evaluate(case, [output], "fixture", "2026-12-05T08:00:00")


if __name__ == "__main__":
    unittest.main()
