"""Offline experiment integrity for HARU neural candidates.

No authorization, confidence from a model, training, or external I/O.
An empirical validation risk is not a prospective safety guarantee.
"""
from dataclasses import dataclass
import math
import unicodedata


def normalized_text(text):
    if type(text) is not str or not text.strip():
        raise ValueError("invalid text")
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def audit_folds(folds):
    """Require disjoint text, semantic rules and unsigned rule/template families.

    Rows must carry independently generated canonical family identifiers,
    including for paraphrases and polarity-flipped negatives. IDs must be
    derived from semantics/templates upstream, not unique row IDs.
    """
    if type(folds) is not dict or set(folds) != {"train", "val", "test"}:
        raise ValueError("expected train, val, test")
    keys = ("rule_family", "template_family", "semantic_id")
    seen = {}
    counts = {}
    for split, rows in folds.items():
        if not isinstance(rows, (tuple, list)) or not rows:
            raise ValueError("empty fold")
        counts[split] = len(rows)
        for row in rows:
            if type(row) is not dict:
                raise ValueError("invalid row")
            values = [("text", normalized_text(row.get("text")))]
            for key in keys:
                value = row.get(key)
                if type(value) is not str or not value.strip():
                    raise ValueError("missing canonical identity")
                values.append((key, value))
            for item in values:
                previous = seen.setdefault(item, split)
                if previous != split:
                    raise ValueError(f"cross-fold {item[0]} overlap")
    return counts


@dataclass(frozen=True)
class OperatingPoint:
    threshold: float | None
    total: int
    accepted: int
    errors: int

    @property
    def coverage(self):
        return self.accepted / self.total

    @property
    def selective_risk(self):
        return self.errors / self.accepted if self.accepted else None


def _prob(x):
    return type(x) in (int, float) and math.isfinite(x) and 0 <= x <= 1


def _validated(records):
    if not isinstance(records, (list, tuple)) or not records:
        raise ValueError("nonempty labeled evaluation required")
    checked = []
    for row in records:
        if (not isinstance(row, (tuple, list)) or len(row) != 2
                or not _prob(row[0]) or type(row[1]) is not bool):
            raise ValueError("invalid confidence or correctness")
        checked.append((float(row[0]), row[1]))
    return checked


def apply_threshold(records, threshold):
    """Evaluate the exact inclusive threshold used by an offline experiment."""
    rows = _validated(records)
    if threshold is None:
        return OperatingPoint(None, len(rows), 0, 0)
    if not _prob(threshold):
        raise ValueError("invalid threshold")
    selected = [correct for confidence, correct in rows if confidence >= threshold]
    return OperatingPoint(float(threshold), len(rows), len(selected), selected.count(False))


def select_threshold(validation, max_risk=0.05, min_accepted=1):
    """Maximize empirical coverage subject to risk and minimum count.

    Treat tied scores atomically. None explicitly means reject all, including
    score 1.0. Fit on validation only; evaluate once on a separate test fold.
    """
    rows = _validated(validation)
    if not _prob(max_risk) or type(min_accepted) is not int or min_accepted < 1:
        raise ValueError("invalid selection policy")
    groups = {}
    for confidence, correct in rows:
        n, errors = groups.get(confidence, (0, 0))
        groups[confidence] = (n + 1, errors + int(not correct))
    best = OperatingPoint(None, len(rows), 0, 0)
    n = errors = 0
    for confidence in sorted(groups, reverse=True):
        dn, de = groups[confidence]
        n += dn
        errors += de
        if n >= min_accepted and errors / n <= max_risk:
            best = OperatingPoint(confidence, len(rows), n, errors)
    return best
