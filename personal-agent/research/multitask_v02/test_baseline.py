import json
from pathlib import Path
from unittest import TestCase

from baseline import fit, report
from split_protocol import build_splits, validate_splits


class BaselineTest(TestCase):
    def test_result_reproducible_and_disjoint(self):
        r = report()
        self.assertEqual(r, report())
        self.assertEqual(r["split_sha256"],validate_splits(build_splits())["manifest_sha256"])
        self.assertEqual(r["transformer_status"],"not_run")

    def test_unknown_tokens_fall_back_deterministically(self):
        train = [{"text":"가상 메모", "label":"a"}, {"text":"가상 일정","label":"b"}]
        self.assertEqual(fit(train,"label")("☄☄"),"a")

    def test_metrics_do_not_report_actual_execution(self):
        r = report()["evaluations"]["test"]
        self.assertEqual(r["majority"]["counts"]["unanswerable_examples"],24)
        self.assertEqual(r["majority"]["false_answerable"],0)
        self.assertEqual(r["trained_ngram"]["all_O_slot_span_f1"],0.0)
        self.assertEqual(r["trained_ngram"]["rows"],40)
