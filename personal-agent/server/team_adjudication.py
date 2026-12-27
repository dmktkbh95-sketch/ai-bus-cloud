"""Compare explicitly supplied candidate/evidence metadata, without model calls.

This is an offline advisory report, not an evaluator or an approval gate. Exact
IDs and digests bind the supplied assertions, but neither identify a real
reviewer nor establish that any artifact exists or test actually ran. A trusted
human or execution verifier must independently check the evidence.
"""
import json
import re
import sys

MAX_BYTES = 262144
MAX_PROPOSALS = 12
MAX_CRITERIA = 20
MAX_REVIEWS = 480
_ID = re.compile(r'[a-z0-9][a-z0-9._:-]{0,95}')
_DIGEST = re.compile(r'[a-f0-9]{64}')
_PACKET = {'task_id', 'criteria', 'proposals', 'reviews'}
_PROPOSAL = {'proposal_id', 'proposer', 'candidate_digest'}
_REVIEW = {'review_id', 'task_id', 'candidate_digest', 'criterion_id',
           'criterion_digest', 'reviewer', 'result', 'evidence_digest'}


def _id(value):
    if type(value) is not str or _ID.fullmatch(value) is None:
        raise ValueError('invalid_identifier')
    return value


def _digest(value):
    if type(value) is not str or _DIGEST.fullmatch(value) is None:
        raise ValueError('invalid_digest')
    return value


def _shape(value, expected):
    if type(value) is not dict or set(value) != expected:
        raise ValueError('invalid_shape')


def _bounded_list(value, minimum, maximum):
    if type(value) is not list or not minimum <= len(value) <= maximum:
        raise ValueError('invalid_list_bounds')


def _summarize(rows):
    results = {row['result'] for row in rows}
    if 'pass' in results and 'fail' in results:
        state = 'conflicting_evidence'
    elif not rows or 'unknown' in results:
        state = 'evidence_missing_or_unknown'
    elif results == {'pass'}:
        state = 'reported_pass'
    else:
        state = 'reported_fail'
    return {'state': state,
            'review_ids': sorted(row['review_id'] for row in rows),
            'evidence_digests': sorted(row['evidence_digest'] for row in rows)}


def adjudicate(packet):
    """Return a conditional review recommendation, never select by vote count.

    Require exact task, candidate, criterion and fixture digest matches. A
    candidate needs all criteria reported; a unique all-pass candidate may be
    recommended only after every alternative is explicitly reported to fail.
    Conflicting/unknown/missing reports prevent selection regardless of votes.
    Exact duplicate candidate digests are grouped, not counted as votes.
    """
    _shape(packet, _PACKET)
    task = _id(packet['task_id'])
    criteria = packet['criteria']
    if type(criteria) is not dict or not 1 <= len(criteria) <= MAX_CRITERIA:
        raise ValueError('invalid_criteria')
    for criterion, digest in criteria.items():
        _id(criterion)
        _digest(digest)
    proposals = packet['proposals']
    _bounded_list(proposals, 2, MAX_PROPOSALS)
    candidate_ids, proposer_ids, grouped = set(), set(), {}
    for row in proposals:
        _shape(row, _PROPOSAL)
        proposal, proposer = _id(row['proposal_id']), _id(row['proposer'])
        candidate = _digest(row['candidate_digest'])
        if proposal in candidate_ids or proposer in proposer_ids:
            raise ValueError('duplicate_proposal_or_proposer')
        candidate_ids.add(proposal)
        proposer_ids.add(proposer)
        grouped.setdefault(candidate, []).append(proposal)
    reviews = packet['reviews']
    _bounded_list(reviews, 0, MAX_REVIEWS)
    by_candidate = {candidate: {criterion: [] for criterion in criteria} for candidate in grouped}
    review_ids, evidence_digests, review_slots = set(), set(), set()
    for row in reviews:
        _shape(row, _REVIEW)
        review = _id(row['review_id'])
        reviewer = _id(row['reviewer'])
        candidate = _digest(row['candidate_digest'])
        criterion = _id(row['criterion_id'])
        fixture = _digest(row['criterion_digest'])
        evidence = _digest(row['evidence_digest'])
        slot = (reviewer, candidate, criterion)
        if (_id(row['task_id']) != task or candidate not in grouped
                or criterion not in criteria or fixture != criteria[criterion]):
            raise ValueError('out_of_scope_review')
        if reviewer in proposer_ids:
            raise ValueError('proposer_review_not_separate')
        if type(row['result']) is not str or row['result'] not in ('pass', 'fail', 'unknown'):
            raise ValueError('invalid_result')
        if review in review_ids or evidence in evidence_digests or slot in review_slots:
            raise ValueError('duplicate_review_evidence')
        review_ids.add(review)
        evidence_digests.add(evidence)
        review_slots.add(slot)
        by_candidate[candidate][criterion].append(row)
    candidates = []
    for candidate in sorted(grouped):
        summary = {criterion: _summarize(rows) for criterion, rows in sorted(by_candidate[candidate].items())}
        states = {row['state'] for row in summary.values()}
        if states - {'reported_pass', 'reported_fail'}:
            status = 'needs_review'
        elif states == {'reported_pass'}:
            status = 'all_reported_pass'
        else:
            status = 'reported_failed_criterion'
        candidates.append({'candidate_digest': candidate, 'proposal_ids': sorted(grouped[candidate]),
                           'state': status, 'criteria': summary})
    state, recommended = 'needs_review', None
    passed = [row for row in candidates if row['state'] == 'all_reported_pass']
    if len(passed) == 1 and all(row['state'] != 'needs_review' for row in candidates):
        if len(candidates) == 1:
            state = 'agreement_for_review'
        else:
            state, recommended = 'recommend_for_review', passed[0]['candidate_digest']
    return {'task_id': task, 'state': state, 'candidate_count': len(candidates),
            'criterion_count': len(criteria), 'disagreement_present': len(candidates) > 1,
            'recommended_candidate_digest': recommended, 'candidates': candidates,
            'advisory_only': True, 'independent_verification_performed': False,
            'execution_authorized': False, 'approval_granted': False}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate_json_key')
        result[key] = value
    return result


def main():
    """Bounded UTF-8 JSON stdin; no file/network access or persistent writes."""
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        if not 0 < len(raw) <= MAX_BYTES:
            raise ValueError('invalid_input_size')
        packet = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        report = adjudicate(packet)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        print('invalid_team_adjudication_packet', file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
