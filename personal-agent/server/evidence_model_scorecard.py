"""Offline advisory ranking of model routes against the same frozen benchmark.

Adapted from the evidence-learning pilot in PR #18, with authenticated exact
measurement receipts. A trusted independent evaluator must supply the key and
sign observations after validating unique execution-evidence artifacts. No
runtime key access, model dispatch, approval, authorization or persistence.
A signature binds fields; it does not itself prove test execution or quality.
"""
import hashlib
import hmac
import json
import re

_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}')
_SHA = re.compile(r'[0-9a-f]{64}')
_DOMAIN = b'HARU:offline-model-scorecard:v1\x00'
_FIELDS = {'route','case_id','suite_digest','passed','latency_ms','artifact_digest'}
_MAX_ROUTES = 12
_MAX_CASES = 500
_MIN_CASES = 5


def _identifier(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError('invalid_identifier')
    return value


def _digest(value):
    if type(value) is not str or not _SHA.fullmatch(value):
        raise ValueError('invalid_digest')
    return value


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def _key(key):
    if type(key) is not bytes or len(key) < 32:
        raise ValueError('invalid_evaluator_key')
    return key


def suite_digest(cases):
    """Bind case IDs to exact fixture digests, independent of insertion order."""
    if type(cases) is not dict or not _MIN_CASES <= len(cases) <= _MAX_CASES:
        raise ValueError('invalid_frozen_suite')
    for case_id, fixture_digest in cases.items():
        _identifier(case_id)
        _digest(fixture_digest)
    return hashlib.sha256(b'HARU:benchmark-suite:v1\x00' + _canonical(cases)).hexdigest()


def _measurement(route, case_id, suite, passed, latency_ms, artifact_digest):
    if type(passed) is not bool or type(latency_ms) is not int or not 0 <= latency_ms <= 3600000:
        raise ValueError('invalid_measurement')
    return {'route': _identifier(route), 'case_id': _identifier(case_id),
            'suite_digest': _digest(suite), 'passed': passed,
            'latency_ms': latency_ms, 'artifact_digest': _digest(artifact_digest)}


def _mac(key, measurement):
    return hmac.new(_key(key), _DOMAIN + _canonical(measurement), hashlib.sha256).hexdigest()


def sign_observation(key, route, case_id, suite, passed, latency_ms, artifact_digest):
    """Trusted evaluator only; artifact_digest identifies one exact run receipt,
    not just output text. Keep the signing key outside model-authored inputs.
    """
    measurement = _measurement(route, case_id, suite, passed, latency_ms, artifact_digest)
    return dict(measurement, receipt_mac=_mac(key, measurement))


def rank_verified(routes, cases, observations, key):
    """Return advisory ranking only. Frozen cases must all have verified evidence."""
    _key(key)
    frozen = suite_digest(cases)
    if type(routes) not in (list, tuple) or not 1 <= len(routes) <= _MAX_ROUTES:
        raise ValueError('invalid_roster')
    routes = tuple(_identifier(r) for r in routes)
    if len(set(routes)) != len(routes):
        raise ValueError('duplicate_route')
    if type(observations) not in (list, tuple) or len(observations) > len(routes)*len(cases):
        raise ValueError('invalid_observations')
    grouped = {route: {} for route in routes}
    used_artifacts = set()
    for row in observations:
        if type(row) is not dict or set(row) != _FIELDS | {'receipt_mac'}:
            raise ValueError('invalid_receipt_shape')
        observed = _measurement(row['route'], row['case_id'], row['suite_digest'],
                                row['passed'], row['latency_ms'], row['artifact_digest'])
        signature = _digest(row['receipt_mac'])
        if not hmac.compare_digest(signature, _mac(key, observed)):
            raise ValueError('invalid_receipt_signature')
        route, case, artifact = observed['route'], observed['case_id'], observed['artifact_digest']
        if route not in grouped or case not in cases or observed['suite_digest'] != frozen:
            raise ValueError('out_of_scope_receipt')
        if artifact in used_artifacts or case in grouped[route]:
            raise ValueError('duplicate_evidence')
        used_artifacts.add(artifact)
        grouped[route][case] = observed
    ranked, excluded = [], []
    for route, evidence in grouped.items():
        if set(evidence) != set(cases):
            excluded.append(route)
            continue
        ranked.append({'route':route,'passed':sum(row['passed'] for row in evidence.values()),
                       'cases':len(cases),'total_latency_ms':sum(row['latency_ms'] for row in evidence.values())})
    # Equal denominators: accuracy first, latency only as a tie break, deterministic ID.
    ranked.sort(key=lambda row: (-row['passed'],row['total_latency_ms'],row['route']))
    return {'advisory_only':True,'suite_digest':frozen,'ranked':ranked,
            'excluded_incomplete':sorted(excluded)}
