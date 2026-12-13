"""Offline typed Horn-rule reasoning with explicit negation.

Inputs are host-verified synthetic facts/rules, not arbitrary model JSON.
This module never authorizes actions, establishes real-world evidence,
parses natural language, updates memory, or supplies calibrated confidence.
"""
from dataclasses import dataclass
from typing import Literal

Verdict = Literal["entailed", "contradicted", "unknown"]
MAX_FACTS = 256
MAX_RULES = 128
MAX_PREMISES = 8


@dataclass(frozen=True)
class Atom:
    predicate: str
    entity: str
    negated: bool = False

    def __post_init__(self):
        for value in (self.predicate, self.entity):
            if (type(value) is not str or not value or len(value) > 128
                    or not value.isidentifier()):
                raise ValueError("invalid atom identifier")
        if type(self.negated) is not bool:
            raise ValueError("invalid polarity")

    def opposite(self):
        return Atom(self.predicate, self.entity, not self.negated)


@dataclass(frozen=True)
class Rule:
    premises: tuple[Atom, ...]
    conclusion: Atom

    def __post_init__(self):
        if (type(self.premises) is not tuple
                or not 1 <= len(self.premises) <= MAX_PREMISES
                or any(type(a) is not Atom for a in self.premises)
                or type(self.conclusion) is not Atom):
            raise ValueError("invalid rule")
        if len(set(self.premises)) != len(self.premises):
            raise ValueError("duplicate premise")
        if any(a.opposite() in self.premises for a in self.premises):
            raise ValueError("contradictory premises")


@dataclass(frozen=True)
class Result:
    verdict: Verdict
    reason: str
    # Identifiers are positions in the input; no model-generated explanation.
    proof: tuple[str, ...] = ()


def infer(facts: tuple[Atom, ...], rules: tuple[Rule, ...], query: Atom) -> Result:
    """Open-world forward chaining; no inverse inference or contraposition.

    Contradictory input or derived facts conservatively invalidate the
    entire result. Cycles without an established premise derive nothing.
    Work is bounded by the number of distinct conclusions and input limits.
    """
    if (type(facts) is not tuple or len(facts) > MAX_FACTS
            or any(type(a) is not Atom for a in facts)
            or type(rules) is not tuple or len(rules) > MAX_RULES
            or any(type(r) is not Rule for r in rules)
            or type(query) is not Atom):
        raise ValueError("invalid or oversized reasoning input")
    known: dict[Atom, tuple[str, ...]] = {}
    for i, atom in enumerate(facts):
        if atom.opposite() in known:
            return Result("unknown", "conflicting_facts")
        known.setdefault(atom, (f"fact:{i}",))
    for _ in range(len(rules) + 1):
        changed = False
        for i, rule in enumerate(rules):
            if not all(a in known for a in rule.premises):
                continue
            head = rule.conclusion
            if head.opposite() in known:
                return Result("unknown", "conflicting_derivations")
            if head not in known:
                trace = dict.fromkeys(
                    step for a in rule.premises for step in known[a]
                )
                trace[f"rule:{i}"] = None
                known[head] = tuple(trace)
                changed = True
        if not changed:
            break
    else:
        return Result("unknown", "inference_limit")
    if query in known:
        return Result("entailed", "supported", known[query])
    if query.opposite() in known:
        return Result("contradicted", "explicit_opposite_supported",
                      known[query.opposite()])
    return Result("unknown", "insufficient_evidence")
