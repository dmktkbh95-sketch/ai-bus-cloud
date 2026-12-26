"""Synthetic, offline learning tests. No real user records or external calls."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

SERVER = Path(__file__).resolve().parents[1] / 'server'
sys.path.insert(0, str(SERVER))
from workflow_learning import recommend_change


def receipt(evidence_id, approach, status, failure_reason=None, workflow='fixture'):
    return {'workflow_id': workflow, 'approach_id': approach, 'evidence_id': evidence_id,
            'stage': 'test', 'status': status, 'failure_reason': failure_reason}


class WorkflowLearningTest(unittest.TestCase):
    def test_evidence_backed_candidate_is_not_approval(self):
        rows = [receipt('f1', 'current', 'failed', 'exhausted'),
                receipt('f2', 'current', 'failed', 'exhausted'),
                receipt('p1', 'alternative', 'passed'),
                receipt('p2', 'alternative', 'passed')]
        report = recommend_change('fixture', 'current', rows)
        self.assertEqual(report['status'], 'candidate_for_review')
        self.assertEqual(report['candidates'], ['alternative'])
        self.assertEqual(report['approaches']['alternative']['passed_evidence'], ['p1', 'p2'])
        self.assertEqual(report['approaches']['current']['failure_reasons'], {'exhausted': 2})
        self.assertFalse(report['execution_authorized'])
        self.assertFalse(report['causal_effect_verified'])
        self.assertFalse(report['independently_verified_by_this_tool'])
        self.assertTrue(report['requires_review'])

    def test_duplicates_and_conflicting_receipts_do_not_create_evidence(self):
        first = receipt('f1', 'current', 'failed', 'retry')
        rows = [first, first, receipt('f2', 'current', 'failed', 'retry'),
                receipt('p1', 'alternate', 'passed'), receipt('p1', 'alternate', 'failed', 'permanent'),
                receipt('p2', 'alternate', 'passed')]
        report = recommend_change('fixture', 'current', rows)
        self.assertEqual(report['approaches']['current']['test_attempts'], 2)
        self.assertEqual(report['approaches']['alternate']['test_attempts'], 1)
        self.assertEqual(report['status'], 'evidence_conflict')
        self.assertEqual(report['conflicting_evidence'], ['p1'])
        self.assertEqual(report['candidates'], [])

    def test_unknown_does_not_become_failure_or_success(self):
        report = recommend_change('fixture', 'current', [receipt('u1', 'current', 'unknown'),
                                   receipt('p1', 'other', 'passed'), receipt('p2', 'other', 'passed')])
        self.assertEqual(report['approaches']['current']['test_attempts'], 0)
        self.assertIsNone(report['approaches']['current']['test_success_rate'])
        self.assertEqual(report['approaches']['current']['unknown_evidence'], ['u1'])
        self.assertEqual(report['status'], 'insufficient_evidence')
        self.assertEqual(report['candidates'], [])

    def test_quarantine_or_unsafe_cannot_become_retry_recommendation(self):
        for reason in ('unsafe', 'quarantine', 'unknown'):
            with self.subTest(reason=reason):
                rows = [receipt('f1', 'current', 'failed', reason),
                        receipt('f2', 'current', 'failed', 'retry'),
                        receipt('p1', 'alt', 'passed'), receipt('p2', 'alt', 'passed')]
                report = recommend_change('fixture', 'current', rows)
                self.assertEqual(report['status'], 'blocked_current_requires_review')
                self.assertEqual(report['candidates'], [])

    def test_unknown_alternative_and_other_workflow_cannot_promote(self):
        rows = [receipt('f1', 'current', 'failed', 'retry'),
                receipt('f2', 'current', 'failed', 'retry'),
                receipt('p1', 'alt', 'passed'), receipt('p2', 'alt', 'passed', workflow='other'),
                receipt('p3', 'alt', 'unknown')]
        report = recommend_change('fixture', 'current', rows)
        self.assertEqual(report['status'], 'insufficient_evidence')
        self.assertEqual(report['candidates'], [])
        self.assertEqual(report['approaches']['alt']['test_attempts'], 1)

    def test_global_evidence_identity_collision_blocks_review(self):
        rows = [receipt('f1', 'current', 'failed', 'retry'),
                receipt('f2', 'current', 'failed', 'retry'),
                receipt('p1', 'alt', 'passed'),
                receipt('p1', 'alt', 'passed', workflow='other'),
                receipt('p2', 'alt', 'passed')]
        report = recommend_change('fixture', 'current', rows)
        self.assertEqual(report['status'], 'evidence_conflict')
        self.assertEqual(report['conflicting_evidence'], ['p1'])
        self.assertEqual(report['candidates'], [])

    def test_tied_candidates_are_all_review_hypotheses_not_ranked(self):
        rows = [receipt('f1', 'current', 'failed', 'retry'),
                receipt('f2', 'current', 'failed', 'retry'),
                receipt('p1', 'z_alt', 'passed'), receipt('p2', 'z_alt', 'passed'),
                receipt('p3', 'a_alt', 'passed'), receipt('p4', 'a_alt', 'passed')]
        report = recommend_change('fixture', 'current', rows)
        self.assertEqual(report['candidates'], ['a_alt', 'z_alt'])
        self.assertEqual(report, recommend_change('fixture', 'current', rows[::-1]))
        self.assertFalse(report['execution_authorized'])

    def test_reject_malformed_or_oversized_receipts(self):
        bad = receipt('f1', 'current', 'failed', 'retry')
        bad['raw_payload'] = '<irrelevant>'
        with self.assertRaises(ValueError):
            recommend_change('fixture', 'current', [bad])
        with self.assertRaises(ValueError):
            recommend_change('fixture', 'current', [receipt('f1', 'current', 'passed', 'retry')])
        with self.assertRaises(ValueError):
            recommend_change('fixture', 'current', [receipt('f1', 'current', 'unknown')]*1001)

    def test_cli_real_module_returns_read_only_json(self):
        document = {'workflow_id': 'fixture', 'current_approach': 'current', 'receipts': []}
        run = subprocess.run([sys.executable, str(SERVER / 'workflow_learning.py')],
                             input=json.dumps(document).encode(), capture_output=True, check=True)
        out = json.loads(run.stdout)
        self.assertEqual(out['status'], 'insufficient_evidence')
        self.assertFalse(out['execution_authorized'])
        bad = subprocess.run([sys.executable, str(SERVER / 'workflow_learning.py')],
                             input=b'{"workflow_id":"x","workflow_id":"y"}', capture_output=True)
        self.assertEqual(bad.returncode, 2)
        self.assertFalse(bad.stdout)


if __name__ == '__main__':
    unittest.main()
