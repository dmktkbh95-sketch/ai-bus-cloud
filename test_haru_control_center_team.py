"""Synthetic E2E: public-only assignment → independent proposals → critic → verdict."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

SERVER = Path(__file__).resolve().parent / 'personal-agent' / 'server'
sys.path.insert(0, str(SERVER))
import control_center_team as team


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def setup(kind='public_planning'):
    task = {'task_id':'synthetic-public-1', 'kind':kind,
            'scope_digest':team.template_digest(kind), 'owner_receipt':digest('owner'),
            'criteria':{'safe':digest('fixture-safe'), 'correct':digest('fixture-correct')}}
    roster = dict(dot='ready', muse='ready', gemini='ready')
    trusted = copy.deepcopy(task)
    verify_owner = lambda x:x == trusted
    plan = team.assign_public(task, roster, verify_owner)
    return task, roster, verify_owner, plan


def proposals_for(plan, same=False):
    result = []
    for i, slot in enumerate(plan['assignments'][:2]):
        raw = 'candidate-0' if same else f'candidate-{i}'
        result.append({'slot_id':slot['slot_id'], 'actor':slot['actor'],
                       'plan_digest':plan['plan_digest'], 'candidate_digest':digest(raw)})
    return result


def reviews_for(task, plan, proposals):
    critic = plan['assignments'][2]
    round_id = team.proposal_round_digest(plan, proposals)
    rows = []
    for i, candidate in enumerate(sorted({p['candidate_digest'] for p in proposals})):
        for criterion, fixture in task['criteria'].items():
            rows.append({'slot_id':critic['slot_id'], 'actor':critic['actor'],
                         'plan_digest':plan['plan_digest'], 'round_digest':round_id,
                         'candidate_digest':candidate, 'criterion_id':criterion, 'criterion_digest':fixture,
                         'result':'fail' if i == 1 and criterion == 'safe' else 'pass',
                         'evidence_digest':digest(f'run-{i}-{criterion}')})
    return rows


class TeamControlCenter(unittest.TestCase):
    def test_all_categories_assign_distinct_roles_parallel_then_critic(self):
        expected = {'public_planning':'muse', 'public_oss_research':'gemini', 'public_code_review':'dot'}
        for kind, lead in expected.items():
            task, roster, owner, plan = setup(kind)
            self.assertEqual(plan['state'], 'ready_for_advisory')
            self.assertEqual(plan['assignments'][0]['actor'], lead)
            self.assertEqual(len({r['actor'] for r in plan['assignments']}), 3)
            self.assertEqual(plan['assignments'][0]['depends_on'], [])
            self.assertEqual(plan['assignments'][1]['depends_on'], [])
            self.assertEqual(plan['assignments'][2]['depends_on'], [r['slot_id'] for r in plan['assignments'][:2]])
            self.assertFalse(plan['execution_authorized'])
            self.assertFalse(plan['provider_readiness_verified'])
            self.assertFalse(plan['canonical_completion_verified'])

    def test_fixed_scope_owner_and_roster_fail_closed(self):
        task, roster, owner, plan = setup()
        forged = dict(task, scope_digest=digest('private task text'))
        with self.assertRaises(ValueError): team.assign_public(forged, roster, lambda _:True)
        with self.assertRaises(ValueError): team.assign_public(dict(task, prompt='private text'), roster, owner)
        with self.assertRaises(PermissionError): team.assign_public(task, roster, lambda _:False)
        with self.assertRaises(ValueError): team.assign_public(task, dict(roster, other='ready'), owner)
        missing = team.assign_public(task, dict(roster, gemini='unknown'), owner)
        self.assertEqual(missing['state'], 'waiting_ready')
        self.assertEqual(missing['assignments'], [])
        self.assertEqual(missing['missing_actors'], ['gemini'])

    def test_progress_holds_until_two_proposals_and_full_critique(self):
        task, roster, owner, plan = setup()
        proposals = proposals_for(plan)
        reviews = reviews_for(task, plan, proposals)
        all_artifacts = {json.dumps(x, sort_keys=True) for x in proposals+reviews}
        verify = lambda row:json.dumps(row['artifact'], sort_keys=True) in all_artifacts and row['task_id']==task['task_id']
        report = team.adjudicate_public(task, roster, plan, proposals[:1], [], owner, verify)
        self.assertEqual(report['state'], 'waiting_proposals')
        self.assertIsNone(report['conclusion'])
        report = team.adjudicate_public(task, roster, plan, proposals, reviews[:-1], owner, verify)
        self.assertEqual(report['state'], 'waiting_critiques')
        self.assertIsNone(report['conclusion'])
        report = team.adjudicate_public(task, roster, plan, proposals, reviews, owner, verify)
        self.assertEqual(report['state'], 'advisory_conclusion')
        self.assertEqual(report['conclusion']['state'], 'recommend_for_review')
        self.assertEqual(report['conclusion']['recommended_candidate_digest'], sorted(p['candidate_digest'] for p in proposals)[0])
        self.assertTrue(report['caller_artifacts_attested'])
        self.assertFalse(report['independent_verification_performed'])
        self.assertFalse(report['execution_authorized'])
        self.assertFalse(report['approval_granted'])
        self.assertFalse(report['canonical_completion_verified'])
        self.assertEqual(report['paid_api_calls'], 0)
        self.assertEqual({r['actor'] for r in report['proposals']}, {p['actor'] for p in proposals})
        self.assertEqual({r['artifact_digest'] for r in report['critiques']}, {p['evidence_digest'] for p in reviews})

    def test_reject_wrong_role_wrong_round_unverified_and_early_review(self):
        task, roster, owner, plan = setup()
        proposals = proposals_for(plan)
        reviews = reviews_for(task, plan, proposals)
        verifier = lambda _:True
        wrong = copy.deepcopy(reviews); wrong[0]['actor'] = proposals[0]['actor']
        with self.assertRaises(ValueError): team.adjudicate_public(task, roster, plan, proposals, wrong, owner, verifier)
        wrong = copy.deepcopy(reviews); wrong[0]['round_digest'] = digest('stale')
        with self.assertRaises(ValueError): team.adjudicate_public(task, roster, plan, proposals, wrong, owner, verifier)
        with self.assertRaises(ValueError): team.adjudicate_public(task, roster, plan, proposals[:1], reviews, owner, verifier)
        wrong = copy.deepcopy(plan); wrong['assignments'][0]['actor'] = 'gemini'
        with self.assertRaises(ValueError): team.adjudicate_public(task, roster, wrong, proposals, reviews, owner, verifier)
        report = team.adjudicate_public(task, roster, plan, proposals, reviews, owner, lambda _:False)
        self.assertEqual(report['state'], 'artifact_review_required')
        self.assertIsNone(report['conclusion'])
        self.assertFalse(report['caller_artifacts_attested'])

    def test_agreement_and_unknown_verdict_never_claim_completed(self):
        task, roster, owner, plan = setup()
        proposals = proposals_for(plan, same=True)
        reviews = reviews_for(task, plan, proposals)
        report = team.adjudicate_public(task, roster, plan, proposals, reviews, owner, lambda _:True)
        self.assertEqual(report['conclusion']['state'], 'agreement_for_review')
        self.assertFalse(report['canonical_completion_verified'])
        reviews[0]['result'] = 'unknown'
        report = team.adjudicate_public(task, roster, plan, proposals, reviews, owner, lambda _:True)
        self.assertEqual(report['state'], 'advisory_conclusion')
        self.assertEqual(report['conclusion']['state'], 'needs_review')
        self.assertFalse(report['canonical_completion_verified'])

    def test_cli_synthetic_demo_no_external_work(self):
        result = subprocess.run([sys.executable, str(SERVER/'control_center_team.py'), '--synthetic-demo'], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report['synthetic_demo'])
        self.assertFalse(report['real_model_results'])
        self.assertEqual(report['state'], 'advisory_conclusion')
        self.assertEqual(report['paid_api_calls'], 0)
        self.assertFalse(report['canonical_completion_verified'])

if __name__ == '__main__': unittest.main()
