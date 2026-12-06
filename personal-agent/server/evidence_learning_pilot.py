"""Offline evidence-based model ranking pilot; never calls or authorizes a model."""
from dataclasses import dataclass
from fractions import Fraction
import re

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")

def identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("invalid_identifier")
    return value

@dataclass(frozen=True)
class Observation:
    route: str
    case_id: str
    suite_digest: str
    passed: bool
    latency_ms: int
    receipt_digest: str

def rank(routes, cases, suite_digest, observations, *, min_cases=5):
    """Rank eligible routes on the same frozen cases. Missing evidence excludes a route.
    Inputs must originate from a trusted host verifier, not model-authored claims.
    This function checks shape and consistency, not receipt authenticity.
    """
    if not isinstance(suite_digest, str) or not _SHA.fullmatch(suite_digest):
        raise ValueError("bad_suite_digest")
    routes, cases = tuple(map(identifier, routes)), tuple(map(identifier, cases))
    if len(set(routes)) != len(routes) or len(set(cases)) != len(cases):
        raise ValueError("duplicate_catalog")
    if type(min_cases) is not int or min_cases < 1 or len(cases) < min_cases:
        raise ValueError("insufficient_frozen_cases")
    grouped = {r: {} for r in routes}
    receipts = set()
    for o in observations:
        if not isinstance(o, Observation):
            raise ValueError("bad_observation")
        if o.route not in grouped or o.case_id not in cases or o.suite_digest != suite_digest:
            raise ValueError("out_of_scope_observation")
        if type(o.passed) is not bool or type(o.latency_ms) is not int or not 0 <= o.latency_ms <= 3600000:
            raise ValueError("invalid_measurement")
        if not isinstance(o.receipt_digest, str) or not _SHA.fullmatch(o.receipt_digest):
            raise ValueError("invalid_receipt_digest")
        if o.receipt_digest in receipts or o.case_id in grouped[o.route]:
            raise ValueError("duplicate_evidence")
        receipts.add(o.receipt_digest)
        grouped[o.route][o.case_id] = o
    scored = []
    excluded = []
    for route, evidence in grouped.items():
        if set(evidence) != set(cases):
            excluded.append(route)
            continue
        passed = sum(o.passed for o in evidence.values())
        elapsed = sum(o.latency_ms for o in evidence.values())
        scored.append((route, passed, len(cases), elapsed))
    scored.sort(key=lambda x: (-Fraction(x[1], x[2]), Fraction(x[3], x[2]), x[0]))
    return {"ranked": [{"route": r, "passed": p, "cases": n, "total_latency_ms": t}
                       for r,p,n,t in scored],
            "excluded_incomplete": sorted(excluded)}

@dataclass(frozen=True)
class Lesson:
    lesson_id: str
    task_family: str
    procedure_id: str
    receipt_digest: str
    approved: bool

def approved_procedures(lessons, task_family, verified_receipts):
    """Select procedure IDs only from explicit approvals and host-verified receipts.
    Never ingest model prose, execute procedures, or change any permissions.
    """
    identifier(task_family)
    approved = set()
    seen = set()
    for lesson in lessons:
        if not isinstance(lesson, Lesson):
            raise ValueError("bad_lesson")
        identifier(lesson.lesson_id)
        identifier(lesson.task_family)
        identifier(lesson.procedure_id)
        if lesson.lesson_id in seen:
            raise ValueError("duplicate_lesson")
        seen.add(lesson.lesson_id)
        if type(lesson.approved) is not bool:
            raise ValueError("invalid_approval")
        if not isinstance(lesson.receipt_digest, str) or not _SHA.fullmatch(lesson.receipt_digest):
            raise ValueError("invalid_receipt_digest")
        if lesson.approved and lesson.task_family == task_family and lesson.receipt_digest in verified_receipts:
            approved.add(lesson.procedure_id)
    return sorted(approved)
