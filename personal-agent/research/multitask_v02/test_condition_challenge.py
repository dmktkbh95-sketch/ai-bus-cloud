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
