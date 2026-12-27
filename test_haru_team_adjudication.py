"""Synthetic, offline adjudication acceptance tests: no provider calls or effects."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent
SERVER = ROOT / 'personal-agent' / 'server'
sys.path.insert(0, str(SERVER))
from team_adjudication import adjudicate


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def fixture():
    return {'task_id': 'synthetic-task',
            'criteria': {'correctness': sha('fixture-a'), 'safety': sha('fixture-b')},
            'proposals': [{'proposal_id': 'a', 'proposer': 'model-a', 'candidate_digest': sha('candidate-a')},
                          {'proposal_id': 'b', 'proposer': 'model-b', 'candidate_digest': sha('candidate-b')}],
            'reviews': []}


def add_review(packet, candidate, criterion, verdict, reviewer='reviewer-1'):
    n = len(packet['reviews'])
    row = {'review_id': f'review-{n}', 'task_id': packet['task_id'],
           'candidate_digest': packet['proposals'][candidate]['candidate_digest'],
           'criterion_id': criterion, 'criterion_digest': packet['criteria'][criterion],
           'reviewer': reviewer, 'result': verdict, 'evidence_digest': sha(f'evidence-{n}')}
    packet['reviews'].append(row)
    return row


def complete(packet):
    for i in (0, 1):
        for criterion in packet['criteria']:
            add_review(packet, i, criterion, 'fail' if (i, criterion) == (1, 'correctness') else 'pass')
    return packet


class AdjudicationTests(unittest.TestCase):
    def test_unique_pass_with_known_failed_alternative(self):
        packet = complete(fixture())
        report = adjudicate(packet)
        self.assertEqual(report['state'], 'recommend_for_review')
        self.assertEqual(report['recommended_candidate_digest'], packet['proposals'][0]['candidate_digest'])
        self.assertTrue(report['advisory_only'])
        self.assertFalse(report['independent_verification_performed'])
        self.assertFalse(report['execution_authorized'])
        self.assertFalse(report['approval_granted'])
        self.assertEqual(report['criterion_count'], 2)
        self.assertEqual(report['candidate_count'], 2)

    def test_partial_or_conflicting_results_fail_closed(self):
        packet = complete(fixture())
        packet['reviews'].pop()
        report = adjudicate(packet)
        self.assertEqual(report['state'], 'needs_review')
        self.assertIsNone(report['recommended_candidate_digest'])
        packet = complete(fixture())
        add_review(packet, 0, 'safety', 'fail', 'reviewer-2')
        report = adjudicate(packet)
        self.assertEqual(report['state'], 'needs_review')
        candidate = next(c for c in report['candidates'] if c['candidate_digest'] == packet['proposals'][0]['candidate_digest'])
        self.assertEqual(candidate['criteria']['safety']['state'], 'conflicting_evidence')

    def test_unknown_and_order_do_not_change_recommendation_semantics(self):
        packet = complete(fixture())
        expected = adjudicate(packet)
        packet['proposals'].reverse(); packet['reviews'].reverse()
        packet['criteria'] = dict(reversed(list(packet['criteria'].items())))
        self.assertEqual(adjudicate(packet), expected)
        packet['reviews'][0]['result'] = 'unknown'
        report = adjudicate(packet)
        self.assertEqual(report['state'], 'needs_review')
        self.assertIsNone(report['recommended_candidate_digest'])

    def test_many_agents_do_not_outvote_counterevidence(self):
        packet = complete(fixture())
        for n in range(3, 8):
            add_review(packet, 0, 'safety', 'pass', f'reviewer-{n}')
        add_review(packet, 0, 'safety', 'fail', 'reviewer-8')
        self.assertEqual(adjudicate(packet)['state'], 'needs_review')

    def test_identical_candidates_are_grouped_not_votes(self):
        packet = fixture()
        packet['proposals'][1]['candidate_digest'] = packet['proposals'][0]['candidate_digest']
        add_review(packet, 0, 'correctness', 'pass')
        add_review(packet, 0, 'safety', 'pass')
        result = adjudicate(packet)
        self.assertEqual(result['candidate_count'], 1)
        self.assertEqual(result['state'], 'agreement_for_review')
        self.assertIsNone(result['recommended_candidate_digest'])
        self.assertEqual(result['candidates'][0]['proposal_ids'], ['a','b'])

    def test_tied_and_failed_alternatives_not_selected(self):
        packet = complete(fixture())
        packet['reviews'][2]['result'] = 'pass'
        self.assertEqual(adjudicate(packet)['state'], 'needs_review')
        packet['reviews'][0]['result'] = 'fail'
        packet['reviews'][2]['result'] = 'fail'
        self.assertEqual(adjudicate(packet)['state'], 'needs_review')

    def test_reject_self_review_or_replay_and_wrong_artifact(self):
        for key, value in [('reviewer', 'model-b'), ('task_id', 'other-task'),
                           ('criterion_digest', sha('wrong')), ('candidate_digest', sha('unknown'))]:
            packet = complete(fixture())
            packet['reviews'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                adjudicate(packet)
        packet = complete(fixture())
        row = copy.deepcopy(packet['reviews'][0]); row['review_id'] = 'new-id'; row['evidence_digest'] = sha('new')
        packet['reviews'].append(row)
        with self.assertRaises(ValueError): adjudicate(packet)
        packet = complete(fixture()); packet['reviews'][1]['evidence_digest'] = packet['reviews'][0]['evidence_digest']
        with self.assertRaises(ValueError): adjudicate(packet)

    def test_reject_invalid_types_bounds_and_extra_fields(self):
        packet = fixture(); packet['criteria'] = {}
        with self.assertRaises(ValueError): adjudicate(packet)
        packet = fixture(); packet['proposals'][0]['proposer'] = 'MODEL-A'
        with self.assertRaises(ValueError): adjudicate(packet)
        packet = complete(fixture()); packet['reviews'][0]['result'] = True
        with self.assertRaises(ValueError): adjudicate(packet)
        packet = fixture(); packet['proposals'][0]['approval'] = True
        with self.assertRaises(ValueError): adjudicate(packet)

    def test_cli_accepts_only_bounded_json_and_report(self):
        command = [sys.executable, str(SERVER / 'team_adjudication.py')]
        result = subprocess.run(command, input=json.dumps(complete(fixture())).encode(), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['state'], 'recommend_for_review')
        for data in (b'{"task_id":"a","task_id":"b"}', b' ' * 262145):
            result = subprocess.run(command, input=data, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)


if __name__ == '__main__':
    unittest.main()
