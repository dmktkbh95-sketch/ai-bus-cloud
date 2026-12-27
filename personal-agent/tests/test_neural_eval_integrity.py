"""Regression tests for the neural experiment boundary."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neural.eval_integrity import audit_folds, apply_threshold, select_threshold


def fixture():
    return {s: [dict(text=f"합성 {s}", rule_family=f"r-{s}",
                     template_family=f"t-{s}", semantic_id=f"m-{s}")]
            for s in ("train", "val", "test")}


class EvalIntegrityTests(unittest.TestCase):
    def test_clean_folds(self):
        self.assertEqual(audit_folds(fixture()), {"train": 1, "val": 1, "test": 1})

    def test_family_and_semantic_overlap_rejected(self):
        for key in ("rule_family", "template_family", "semantic_id"):
            folds = fixture()
            folds["test"][0][key] = folds["train"][0][key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                audit_folds(folds)

    def test_normalized_text_overlap_rejected_even_with_new_ids(self):
        folds = fixture()
        folds["test"][0]["text"] = "합성  ＴＲＡＩＮ"
        with self.assertRaisesRegex(ValueError, "text overlap"):
            audit_folds(folds)

    def test_invalid_or_empty_folds(self):
        for change in ({"test": []}, {"test": [{"text": "x"}]}):
            with self.assertRaises(ValueError):
                audit_folds({**fixture(), **change})

    def test_tied_confidence_cannot_hide_errors(self):
        rows = [(.9, True), (.9, False)]
        chosen = select_threshold(rows, .1)
        self.assertIsNone(chosen.threshold)
        self.assertEqual(chosen.coverage, 0)
        self.assertIsNone(chosen.selective_risk)
        self.assertEqual(chosen, apply_threshold(rows, chosen.threshold))

    def test_reject_all_at_one(self):
        rows = [(1., False)]
        self.assertEqual(select_threshold(rows, 0), apply_threshold(rows, None))
        self.assertEqual(apply_threshold(rows, 1).selective_risk, 1)

    def test_maximum_valid_coverage_and_permutation_invariance(self):
        rows = [(.95, True), (.8, False), (.8, True), (.7, True)]
        chosen = select_threshold(rows, .25, min_accepted=2)
        self.assertEqual((chosen.threshold, chosen.accepted, chosen.errors), (.7, 4, 1))
        self.assertEqual(chosen, select_threshold(rows[::-1], .25, 2))
        self.assertEqual(chosen, apply_threshold(rows, chosen.threshold))

    def test_minimum_support_and_holdout(self):
        rows = [(.95, True), (.6, False)]
        self.assertIsNone(select_threshold(rows, 0, 2).threshold)
        fitted = select_threshold(rows, 0)
        test = apply_threshold([(.99, False), (.1, True)], fitted.threshold)
        self.assertEqual(test.selective_risk, 1)
        self.assertEqual(test.coverage, .5)

    def test_invalid_scores_and_labels(self):
        for rows in ([], [(float("nan"), True)], [(float("inf"), False)],
                     [(True, True)], [(1.1, False)], [(.9, 1)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                select_threshold(rows)
