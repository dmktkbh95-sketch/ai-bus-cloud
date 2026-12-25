"""Exact-answer offline benchmark grading for the trusted evaluator.

The evaluator freezes synthetic prompt/expected bytes before collecting runs.
It must independently establish route/run identity, completion and latency.
Untrusted model output is compared as bytes, never parsed as a verdict or code.
No execution, runtime key access, persistence, provider access or authorization.
Exact-byte match measures only this suite; it is not general model quality.
"""
import hashlib
import json
import re

from evidence_model_scorecard import rank_verified, sign_observation, suite_digest

_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}')
_MAX_BYTES = 65536
_RUN_FIELDS = {'route', 'case_id', 'run_id', 'latency_ms', 'output'}


def _bytes(value):
    if type(value) is not bytes or len(value) > _MAX_BYTES:
        raise ValueError('invalid_benchmark_bytes')
    return value


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _digest(domain, data):
    encoded = json.dumps(data, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=True).encode('ascii')
    return _sha(domain + b'\x00' + encoded)


def freeze_fixtures(fixtures):
    """Bind exact prompt and expected bytes without returning their text."""
    if type(fixtures) is not dict or not 5 <= len(fixtures) <= 500:
        raise ValueError('invalid_fixtures')
    frozen = {}
    for cid, pair in fixtures.items():
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError('invalid_fixture_pair')
        prompt, expected = map(_bytes, pair)
        frozen[cid] = _digest(b'HARU:exact-answer-fixture:v1',
                              {'prompt': _sha(prompt), 'expected': _sha(expected)})
    suite_digest(frozen)
    return frozen


def grade_runs(key, routes, frozen, fixtures, records):
    """Return signed scorecard receipts from evaluator-observed run records.

    Supplied records must be independently verified by the trusted caller.
    Missing runs remain missing, not failed; use only completed exact-output
    runs. A receipt is evidence integrity, not proof of actual execution.
    """
    suite = suite_digest(frozen)
    if freeze_fixtures(fixtures) != frozen:
        raise ValueError('fixture_digest_mismatch')
    # Reuse the scorecard's canonical roster and evaluator key validation.
    rank_verified(routes, frozen, [], key)
    if type(records) not in (list, tuple) or len(records) > len(routes)*len(frozen):
        raise ValueError('invalid_run_records')
    seen = set()
    observations = []
    for row in records:
        if type(row) is not dict or set(row) != _RUN_FIELDS:
            raise ValueError('invalid_run_shape')
        route, case, run = row['route'], row['case_id'], row['run_id']
        if (any(type(value) is not str or not _ID.fullmatch(value)
                for value in (route, case, run)) or route not in routes
                or case not in frozen or run in seen):
            raise ValueError('invalid_or_duplicate_run')
        seen.add(run)
        output = _bytes(row['output'])
        elapsed = row['latency_ms']
        if type(elapsed) is not int or not 0 <= elapsed <= 3600000:
            raise ValueError('invalid_latency')
        artifact = _digest(b'HARU:exact-answer-run:v1',
                           {'route':route, 'case':case, 'run':run, 'suite':suite,
                            'latency_ms':elapsed, 'output_sha256':_sha(output)})
        observations.append(sign_observation(key, route, case, suite,
                            output == fixtures[case][1], elapsed, artifact))
    # Reject duplicate route/case pairs and any inconsistent evidence before
    # returning even one receipt to the caller.
    rank_verified(routes, frozen, observations, key)
    return observations
