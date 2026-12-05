"""Offline audit of byte-BIO multitask dataset splits; no model/API calls.

Gold spans are used only by this independent evaluator to mask entity values.
Never expose gold labels or extracted raw examples to the inference runner.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import unicodedata

BIO = {0: ("O", ""), 1: ("B", "TARGET"), 2: ("I", "TARGET"),
       3: ("B", "TIME"), 4: ("I", "TIME"), 5: ("B", "RECIP"),
       6: ("I", "RECIP"), 7: ("B", "QUERY"), 8: ("I", "QUERY")}
NUMBER = re.compile(r"(?<!\w)\d+(?:[,.]\d+)*(?!\w)")
SPACE = re.compile(r"\s+")


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def skeleton(row):
    text = row["text"]
    labels = row["slots"]
    if type(text) is not str or type(labels) is not list:
        raise ValueError("BIO labels must match UTF-8 byte count")
    raw = text.encode("utf-8")
    if len(raw) != len(labels):
        raise ValueError("BIO labels must match UTF-8 byte count")
    segments = []
    last_type = None
    start = 0
    for i, label in enumerate(labels):
        if type(label) is not int or label not in BIO:
            raise ValueError("invalid BIO label")
        prefix, name = BIO[label]
        if prefix == "I" and last_type != name:
            raise ValueError("orphan or mismatched I tag")
        if prefix == "B" or (prefix == "O" and last_type is not None):
            if i > start:
                segments.append((last_type, raw[start:i]))
            start = i
        last_type = name if prefix != "O" else None
    segments.append((last_type, raw[start:]))
    parts = []
    for name, content in segments:
        # Reject byte labels that cut through a UTF-8 code point.
        decoded = content.decode("utf-8")
        parts.append(f"<{name}>" if name else decoded)
    result = unicodedata.normalize("NFKC", "".join(parts)).casefold()
    return SPACE.sub(" ", NUMBER.sub("<NUM>", result)).strip()


def audit(train, val, test):
    splits = {"train": train, "val": val, "test": test}
    if any(not rows for rows in splits.values()):
        raise ValueError("all three splits must contain examples")
    family = {}
    sig = {}
    coverage = {}
    for name, rows in splits.items():
        families = set()
        signatures = []
        labels = Counter()
        for row in rows:
            template, intent, answerable = row["template"], row["intent_name"], row["answerable"]
            if not isinstance(template, str) or not template or not isinstance(intent, str) or not intent or type(answerable) is not bool:
                raise ValueError("invalid metadata")
            families.add(template)
            signatures.append(skeleton(row))
            labels[f"{intent}:{'yes' if answerable else 'no'}"] += 1
        family[name], sig[name], coverage[name] = families, signatures, dict(sorted(labels.items()))
    counts = {}
    for left, right in (("train", "val"), ("train", "test"), ("val", "test")):
        counts[f"{left}_{right}"] = {
            "family_overlap": len(family[left] & family[right]),
            "skeleton_overlap_rows": sum(s in set(sig[left]) for s in sig[right]),
            "right_rows": len(sig[right]),
        }
    intent_sets = {name: {r["intent_name"] for r in rows} for name, rows in splits.items()}
    label_sets = {name: {r["answerable"] for r in rows} for name, rows in splits.items()}
    balance_ready = len({frozenset(v) for v in intent_sets.values()}) == 1 and all(v == {True, False} for v in label_sets.values())
    independent = all(not v["family_overlap"] and not v["skeleton_overlap_rows"] for v in counts.values())
    return {
        "rows": {k: len(v) for k, v in splits.items()},
        "class_balance": coverage,
        "same_intents_and_both_answerable_labels_in_each_split": balance_ready,
        "overlap": counts,
        "independent_split": independent,
        "evaluation_ready": independent and balance_ready,
        "note": "Strict syntactic check; zero overlap does not prove semantic independence or model quality.",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("train", "val", "test"):
        p.add_argument(f"--{name}", required=True)
    p.add_argument("--report", required=True)
    args = p.parse_args()
    report = audit(*(read_rows(getattr(args, n)) for n in ("train", "val", "test")))
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["evaluation_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
