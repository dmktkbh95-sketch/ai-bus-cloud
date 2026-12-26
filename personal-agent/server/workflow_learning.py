"""Read-only workflow learning from supplied test receipts, never policy or execution.

Compare only named approaches to the same workflow. A recommendation is a
review hypothesis based on observations, not an established improvement.
No model, connector, mutable workflow state, or authorization is involved.
"""
import json
import re
import sys
from collections import Counter

from workflow_metrics import summarize_with_rate

MAX_RECEIPTS = 1000
MAX_BYTES = 1024 * 1024
MIN_OBSERVATIONS = 2
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}\Z')
FIELDS = {'workflow_id', 'approach_id', 'evidence_id', 'stage', 'status', 'failure_reason'}
FAILURE_REASONS = {'unsafe', 'permanent', 'exhausted', 'retry', 'quarantine', 'unknown'}
BLOCKING_REASONS = {'unsafe', 'quarantine', 'unknown'}


def _id(value):
    return type(value) is str and bool(ID.fullmatch(value))


def _row(row):
    if type(row) is not dict or set(row) != FIELDS:
        raise ValueError('invalid_receipt')
    if any(not _id(row[k]) for k in ('workflow_id', 'approach_id', 'evidence_id')):
        raise ValueError('invalid_evidence_id')
    if row['stage'] != 'test' or type(row['status']) is not str or row['status'] not in ('passed', 'failed', 'unknown'):
        raise ValueError('invalid_stage_or_outcome')
    reason = row['failure_reason']
    if row['status'] == 'failed':
        if type(reason) is not str or reason not in FAILURE_REASONS:
            raise ValueError('invalid_failure_reason')
    elif reason is not None:
        raise ValueError('unexpected_failure_reason')
    return (row['workflow_id'], row['approach_id'], row['status'], reason)


def _summary(rows):
    observations = [{'stage': 'test', 'evidence_id': eid, 'status': status}
                    for eid, status, _ in rows]
    summary = summarize_with_rate(observations)
    return {'test_attempts': summary['test_attempts'], 'test_passes': summary['test_passes'],
            'test_success_rate': summary['test_success_rate'],
            'passed_evidence': sorted(eid for eid, status, _ in rows if status == 'passed'),
            'failed_evidence': sorted(eid for eid, status, _ in rows if status == 'failed'),
            'unknown_evidence': sorted(eid for eid, status, _ in rows if status == 'unknown'),
            'failure_reasons': dict(sorted(Counter(reason for _, status, reason in rows
                                                   if status == 'failed').items()))}


def recommend_change(workflow_id, current_approach, receipts):
    if not _id(workflow_id) or not _id(current_approach):
        raise ValueError('invalid_workflow_or_approach')
    if type(receipts) is not list or len(receipts) > MAX_RECEIPTS:
        raise ValueError('invalid_receipts')
    # IDs are global, so cross-workflow collisions cannot manufacture tests.
    observed = {}
    for receipt in receipts:
        identity = _row(receipt)
        observed.setdefault(receipt['evidence_id'], set()).add(identity)
    rows = {current_approach: []}
    conflicts = []
    for eid, identities in observed.items():
        relevant = [entry for entry in identities if entry[0] == workflow_id]
        if not relevant:
            continue
        for _, approach, _, _ in relevant:
            rows.setdefault(approach, [])
        if len(identities) != 1:
            conflicts.append(eid)
            continue
        _, approach, status, reason = relevant[0]
        rows[approach].append((eid, status, reason))
    summaries = {approach: _summary(rows[approach]) for approach in sorted(rows)}
    current = summaries[current_approach]
    candidates = []
    if conflicts:
        status = 'evidence_conflict'
    elif BLOCKING_REASONS.intersection(current['failure_reasons']):
        status = 'blocked_current_requires_review'
    elif len(current['failed_evidence']) < MIN_OBSERVATIONS or current['unknown_evidence']:
        status = 'insufficient_evidence'
    else:
        candidates = [approach for approach, summary in summaries.items()
                      if approach != current_approach
                      and summary['test_passes'] >= MIN_OBSERVATIONS
                      and not summary['failed_evidence'] and not summary['unknown_evidence']]
        status = 'candidate_for_review' if candidates else 'insufficient_evidence'
    return {'workflow_id': workflow_id, 'current_approach': current_approach,
            'status': status, 'approaches': summaries, 'candidates': candidates,
            'conflicting_evidence': sorted(conflicts), 'minimum_observations': MIN_OBSERVATIONS,
            'requires_review': True, 'execution_authorized': False,
            'independently_verified_by_this_tool': False, 'causal_effect_verified': False}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate_json_key')
        result[key] = value
    return result


def main():
    if len(sys.argv) != 1:
        print('workflow learning accepts one bounded JSON object via stdin', file=sys.stderr)
        return 2
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        if not 0 < len(raw) <= MAX_BYTES:
            raise ValueError('invalid_input_size')
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        if type(doc) is not dict or set(doc) != {'workflow_id', 'current_approach', 'receipts'}:
            raise ValueError('invalid_document')
        report = recommend_change(doc['workflow_id'], doc['current_approach'], doc['receipts'])
    except (ValueError, TypeError, UnicodeError, RecursionError, OSError):
        print('invalid_workflow_learning_input', file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
