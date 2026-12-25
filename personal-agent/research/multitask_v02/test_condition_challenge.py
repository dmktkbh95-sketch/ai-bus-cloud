from unittest import TestCase
from condition_challenge import frozen_cases, score


class ConditionChallengeTest(TestCase):
    def setUp(self):
        self.cases = frozen_cases()

    def test_gold_reverses_in_all_pairs(self):
        p = {x["id"]:x["answerable"] for x in self.cases}
        d = score(self.cases,p)
        self.assertEqual((d["pair_total"],d["both_correct_pairs"]), (12,12))
        self.assertEqual((d["false_answerable"],d["false_refusal"]), (0,0))

    def test_constant_is_not_a_pair_success(self):
        d = score(self.cases,{x["id"]:True for x in self.cases})
        self.assertEqual((d["correct_cases"],d["both_correct_pairs"],d["false_answerable"]), (12,0,12))

    def test_dropout_and_nonboolean_rejected(self):
        broken = {x["id"]:x["answerable"] for x in self.cases}
        with self.assertRaises(ValueError):
            score(self.cases,{})
        broken[self.cases[0]["id"]] = 1
        with self.assertRaises(ValueError):
            score(self.cases,broken)

    def test_duplicate_case_id_cannot_inflate_denominator(self):
        p = {x["id"]: x["answerable"] for x in self.cases}
        with self.assertRaisesRegex(ValueError, "duplicate case ID"):
            score(self.cases + [dict(self.cases[0])], p)

    def test_duplicate_polarity_with_new_id_cannot_overwrite_pair(self):
        extra = dict(self.cases[0], id="synthetic.extra")
        p = {x["id"]: x["answerable"] for x in self.cases + [extra]}
        with self.assertRaisesRegex(ValueError, "duplicate gold polarity"):
            score(self.cases + [extra], p)

    def test_nonboolean_gold_label_is_rejected(self):
        cases = [dict(x) for x in self.cases]
        cases[0]["answerable"] = 1
        p = {x["id"]: bool(x["answerable"]) for x in cases}
        with self.assertRaisesRegex(ValueError, "invalid case identity or gold label"):
            score(cases, p)

    def test_missing_pair_member_and_extra_prediction_are_rejected(self):
        cases = self.cases[1:]
        p = {x["id"]: x["answerable"] for x in cases}
        with self.assertRaisesRegex(ValueError, "missing pair member"):
            score(cases, p)
        p = {x["id"]: x["answerable"] for x in self.cases}
        p["unexpected"] = False
        with self.assertRaisesRegex(ValueError, "exactly the frozen cases"):
            score(self.cases, p)
