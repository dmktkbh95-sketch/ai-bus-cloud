"""Owner-scoped public advisory team workflow for a Telegram control center.

The local host supplies verified owner scope and artifact assertions. This module
assigns role metadata and adjudicates exact submissions; it does not send prompts,
call or identify providers, run models, create leases, grant approval, or persist.
"""
import argparse
import copy
import hashlib
import json
import re

from team_adjudication import adjudicate

ACTORS = ('dot', 'muse', 'gemini')
# Finite public prompts, not a free-text forwarding mechanism. A trusted host
# must separately decide whether and where a prompt is actually safe to send.
PUBLIC_TEMPLATES = {
    'public_oss_research': 'Compare public open-source approaches for deterministic, offline synthetic duplicate-task detection. Propose methods only; no network actions, private inputs or execution.',
    'public_code_review': 'Review a synthetic duplicate-task validation design for correctness and safe failure. Propose review notes only; no repository access, private inputs or execution.',
    'public_planning': 'Propose a bounded public synthetic plan for validating duplicate-task identifiers. Include acceptance criteria only; no private inputs, tools or execution.',
}
_ROLE_ORDER = {
    'public_oss_research': ('gemini', 'muse', 'dot'),
    'public_code_review': ('dot', 'gemini', 'muse'),
    'public_planning': ('muse', 'dot', 'gemini'),
}
_ID = re.compile(r'[a-z0-9][a-z0-9._:-]{0,95}\Z')
_SHA = re.compile(r'[a-f0-9]{64}\Z')
TASK_FIELDS = {'task_id','kind','scope_digest','owner_receipt','criteria'}
PROPOSAL_FIELDS = {'slot_id','actor','plan_digest','candidate_digest'}
CRITIQUE_FIELDS = {'slot_id','actor','plan_digest','round_digest','candidate_digest',
                   'criterion_id','criterion_digest','result','evidence_digest'}


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=True).encode('ascii')).hexdigest()


def _digest(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def _ident(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _shape(value, fields):
    if type(value) is not dict or set(value) != fields:
        raise ValueError('invalid_team_packet_shape')


def template_digest(kind):
    if type(kind) is not str or kind not in PUBLIC_TEMPLATES:
        raise ValueError('unlisted_public_task_kind')
    return hashlib.sha256(PUBLIC_TEMPLATES[kind].encode('utf-8')).hexdigest()


def _flags():
    return {'execution_authorized':False, 'approval_granted':False,
            'canonical_completion_verified':False, 'provider_readiness_verified':False,
            'independent_verification_performed':False, 'paid_api_calls':0}


def _task(task, verify_owner):
    _shape(task, TASK_FIELDS)
    if (not _ident(task['task_id']) or not _digest(task['owner_receipt'])
            or task['scope_digest'] != template_digest(task['kind'])):
        raise ValueError('unlisted_public_task_scope')
    criteria = task['criteria']
    if (type(criteria) is not dict or not 1 <= len(criteria) <= 20
            or any(not _ident(k) or not _digest(v) for k,v in criteria.items())):
        raise ValueError('invalid_public_criteria')
    if not callable(verify_owner) or verify_owner(copy.deepcopy(task)) is not True:
        raise PermissionError('trusted_owner_scope_required')
    return _hash({'namespace':'haru-control-center-task-v1','task':task})


def assign_public(task, roster, verify_owner):
    """Return a deterministic advisory plan from exact owner scope and roster.

    Readiness flags are supplied by the trusted host; they are not verification
    of peer availability, provider entitlement, or permission to call a model.
    The two proposal slots have no cross-dependencies. Only the third actor may
    submit a critique after the first two exact submissions are present.
    """
    binding = _task(task, verify_owner)
    _shape(roster, set(ACTORS))
    if any(type(v) is not str or v not in ('ready','unknown','unavailable') for v in roster.values()):
        raise ValueError('invalid_roster_state')
    missing = sorted(actor for actor in ACTORS if roster[actor] != 'ready')
    assignments = []
    if not missing:
        for i,(actor,role) in enumerate(zip(_ROLE_ORDER[task['kind']], ('lead','counterproposal','critic'))):
            slot = {'slot_id':_hash([binding,role,actor]), 'actor':actor,'role':role,
                    'depends_on':[row['slot_id'] for row in assignments] if i == 2 else []}
            assignments.append(slot)
    plan = {'task_id':task['task_id'],'kind':task['kind'],'scope_digest':task['scope_digest'],
            'task_binding':binding, 'assignments':assignments,'missing_actors':missing,
            'state':'waiting_ready' if missing else 'ready_for_advisory', **_flags()}
    return dict(plan, plan_digest=_hash(plan))


def _proposal_rows(plan, proposals):
    if type(proposals) is not list or len(proposals) > 2:
        raise ValueError('invalid_proposal_list')
    allowed = {row['slot_id']:row['actor'] for row in plan['assignments'][:2]}
    seen = set()
    for row in proposals:
        _shape(row, PROPOSAL_FIELDS)
        slot = row['slot_id']
        if (not _digest(slot) or slot not in allowed or row['actor'] != allowed[slot]
                or row['plan_digest'] != plan['plan_digest'] or not _digest(row['candidate_digest'])
                or slot in seen):
            raise ValueError('invalid_proposal_binding')
        seen.add(slot)
    return sorted(proposals,key=lambda row:row['slot_id'])


def proposal_round_digest(plan, proposals):
    """Bind critique to both exact proposal submissions, regardless of arrival order."""
    rows = _proposal_rows(plan, proposals)
    if len(rows) != 2:
        raise ValueError('two_proposals_required')
    return _hash({'namespace':'haru-control-center-round-v1','plan_digest':plan['plan_digest'],'proposals':rows})


def _summary(task, plan, state, proposals=(), reviews=(), round_digest=None, conclusion=None, attested=False):
    return {'task_id':task['task_id'], 'kind':task['kind'], 'plan_digest':plan['plan_digest'],
            'state':state, 'proposal_round_digest':round_digest,
            'proposals':[{'slot_id':p['slot_id'],'actor':p['actor'],'candidate_digest':p['candidate_digest']} for p in proposals],
            'critiques':[{'actor':r['actor'],'candidate_digest':r['candidate_digest'],
                          'criterion_id':r['criterion_id'],'artifact_digest':r['evidence_digest'], 'result':r['result']} for r in reviews],
            'conclusion':conclusion,'caller_artifacts_attested':attested, **_flags()}


def adjudicate_public(task, roster, plan, proposals, reviews, verify_owner, verify_artifact):
    """Validate owner/plan, verify exact submissions with trusted local callback.

    The verifier receives a fresh metadata object containing the exact task and
    plan bindings and submission. It must consult a trustworthy local artifact
    source, never treat a provider's own claim or a digest alone as evidence.
    No verifier callback is read from an inbound packet. This module itself
    neither establishes true reviewer independence nor verifies artifact bytes.
    """
    expected = assign_public(task, roster, verify_owner)
    if type(plan) is not dict or plan != expected:
        raise ValueError('stale_or_invalid_plan')
    if not callable(verify_artifact):
        raise ValueError('trusted_artifact_verifier_required')
    if type(reviews) is not list or len(reviews)>40:
        raise ValueError('invalid_critique_list')
    rows = _proposal_rows(plan, proposals)
    if not plan['assignments']:
        if rows or reviews: raise ValueError('unready_plan_submission')
        return _summary(task,plan,'waiting_ready')
    if len(rows)<2 and reviews:
        raise ValueError('critique_requires_two_proposals')
    round_id = proposal_round_digest(plan,rows) if len(rows)==2 else None
    candidates = {p['candidate_digest'] for p in rows}
    critic = plan['assignments'][2]
    review_slots, review_digests = set(), set()
    for row in reviews:
        _shape(row, CRITIQUE_FIELDS)
        candidate, criterion, evidence = row['candidate_digest'],row['criterion_id'],row['evidence_digest']
        if (row['slot_id'] != critic['slot_id'] or row['actor'] != critic['actor']
                or row['plan_digest'] != plan['plan_digest'] or row['round_digest'] != round_id
                or not _digest(candidate) or candidate not in candidates or not _ident(criterion)
                or criterion not in task['criteria'] or row['criterion_digest'] != task['criteria'][criterion]
                or type(row['result']) is not str or row['result'] not in ('pass','fail','unknown')
                or not _digest(evidence) or evidence in candidates or evidence in review_digests
                or evidence in {plan['plan_digest'],round_id,task['scope_digest'],row['criterion_digest']}
                or (candidate,criterion) in review_slots):
            raise ValueError('invalid_critique_binding')
        review_slots.add((candidate,criterion));review_digests.add(evidence)
    ordered_reviews=sorted(reviews,key=lambda r:(r['candidate_digest'],r['criterion_id']))
    for entry in rows+ordered_reviews:
        metadata={'task_id':task['task_id'],'kind':task['kind'],'scope_digest':task['scope_digest'],
                  'task_binding':plan['task_binding'],'plan_digest':plan['plan_digest'],
                  'artifact':copy.deepcopy(entry)}
        try: verified=verify_artifact(metadata) is True
        except Exception: verified=False
        if not verified:
            return _summary(task,plan,'artifact_review_required')
    if len(rows)<2:
        return _summary(task,plan,'waiting_proposals',rows,attested=bool(rows))
    if len(review_slots)!=len(candidates)*len(task['criteria']):
        return _summary(task,plan,'waiting_critiques',rows,ordered_reviews,round_id,attested=True)
    packet={'task_id':task['task_id'],'criteria':task['criteria'],
            'proposals':[{'proposal_id':p['slot_id'],'proposer':p['actor'],'candidate_digest':p['candidate_digest']} for p in rows],
            'reviews':[{'review_id':_hash([round_id,r['candidate_digest'],r['criterion_id']]),
                        'task_id':task['task_id'],'candidate_digest':r['candidate_digest'],'criterion_id':r['criterion_id'],
                        'criterion_digest':r['criterion_digest'],'reviewer':r['actor'],'result':r['result'],
                        'evidence_digest':r['evidence_digest']} for r in ordered_reviews]}
    conclusion=adjudicate(packet)
    return _summary(task,plan,'advisory_conclusion',rows,ordered_reviews,round_id,conclusion,True)


def synthetic_demo():
    """Fixed local synthetic fixture, not a real AI proposal or API call."""
    sha=lambda text:hashlib.sha256(text.encode()).hexdigest()
    kind='public_planning'
    task={'task_id':'synthetic-demo','kind':kind,'scope_digest':template_digest(kind),
          'owner_receipt':sha('synthetic-owner-only'),'criteria':{'unique':sha('unique-ids-fixture')}}
    roster=dict.fromkeys(ACTORS,'ready');owner=lambda x:x==task
    plan=assign_public(task,roster,owner)
    fixture=['a','a','b']
    outputs=[list(dict.fromkeys(fixture)),list(fixture)]
    proposals=[{'slot_id':slot['slot_id'],'actor':slot['actor'],'plan_digest':plan['plan_digest'],
                'candidate_digest':_hash(output)} for slot,output in zip(plan['assignments'],outputs)]
    round_id=proposal_round_digest(plan,proposals);critic=plan['assignments'][2]
    reviews=[]
    for proposal,output in zip(proposals,outputs):
        passed=len(output)==len(set(output))
        reviews.append({'slot_id':critic['slot_id'],'actor':critic['actor'],'plan_digest':plan['plan_digest'],
                        'round_digest':round_id,'candidate_digest':proposal['candidate_digest'],
                        'criterion_id':'unique','criterion_digest':task['criteria']['unique'],
                        'result':'pass' if passed else 'fail','evidence_digest':_hash([output,passed])})
    verified={_hash(row) for row in proposals+reviews}
    verify=lambda x:x['task_id']==task['task_id'] and _hash(x['artifact']) in verified
    return dict(adjudicate_public(task,roster,plan,proposals,reviews,owner,verify),
                synthetic_demo=True,real_model_results=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--synthetic-demo',action='store_true',required=True,
                        help='Run fixed synthetic local demo only. Real scope needs trusted host callbacks.')
    parser.parse_args()
    print(json.dumps(synthetic_demo(),sort_keys=True))


if __name__=='__main__': main()
