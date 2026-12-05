from copy import deepcopy
from unittest import TestCase
from split_protocol import bio_spans, build_splits, lr_multiplier, masked_signature, validate_splits, render


class Protocol(TestCase):
    def test_population_and_manifest(self):
        d = validate_splits(build_splits())
        self.assertEqual([v["rows"] for v in d["counts"].values()], [40, 40, 40])
        self.assertEqual([v["positive"] for v in d["counts"].values()], [16, 16, 16])
        self.assertEqual(list(d["masked_skeleton_overlap"].values()), [0, 0, 0])
        self.assertEqual(d, validate_splits(build_splits()))

    def test_changed_template_id_cannot_hide_duplicate_skeleton(self):
        s = build_splits()
        r = deepcopy(s["train"][0])
        r["id"] = "synthetic.test.else"
        r["template"] = "another.family"
        s["test"][0] = r
        with self.assertRaisesRegex(ValueError, "skeleton overlap"):
            validate_splits(s)

    def test_changed_slot_values_cannot_hide_duplicate_skeleton(self):
        t = "합성 장소 {x} 일정"
        def sig(val):
            text, slots = render(t, {"x":val})
            return masked_signature({"text":text, "slots":slots})
        self.assertEqual(sig("가상 병원"), sig("별빛 공원"))

    def test_invalid_bio_or_truncation_fails_closed(self):
        with self.assertRaises(ValueError):
            masked_signature({"text":"한", "slots":[2, 2, 2]})
        with self.assertRaisesRegex(ValueError,"truncated"):
            validate_splits(build_splits(), max_bytes=2)

    def test_spans_exclude_O_and_require_boundaries(self):
        self.assertEqual(bio_spans([0,1,2,2,0,3,4]), {(1,1,4),(3,5,7)})
        self.assertFalse(bio_spans([0,0,2]))

    def test_lambda_returns_multiplier_not_absolute_lr(self):
        warm = 5
        base = 3e-4
        rates = [base * lr_multiplier(s, 100, warm) for s in range(101)]
        self.assertEqual(rates[warm], base)
        self.assertEqual(max(rates), base)
        self.assertEqual(rates[-1], 0)
        self.assertEqual(rates[2], base * .4)


if __name__ == "__main__":
    import unittest
    unittest.main()
