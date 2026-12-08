"""Audit disjoint synthetic template families, including known proper-name aliases."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import unicodedata

DATES = re.compile(r"\d{4}[-./]\d{1,2}[-./]\d{1,2}|(?:오늘|내일|모레|다음\s*주\s*[월화수목금토일](?:요일)?)")
TIMES = re.compile(r"(?:오전|오후)?\s*\d{1,2}\s*(?:시(?:\s*\d{1,2}\s*분)?|:\d{2})")
NUMS = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
TAGS = {"hospital": "<HOSPITAL>", "person": "<PERSON>", "place": "<PLACE>"}
# Avoid replacing an alias when it is just the first syllables of another name.
ENDING = r"(?=$|[\s,./?!:;)'\-]|(?:에게|에서|한테|으로|까지|부터|께|과|와|를|을|이|가|은|는|에|로|랑|도|님)(?=$|[\s,./?!:;)'\-]))"


def canonical(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def compile_aliases(entities):
    if not isinstance(entities, dict) or set(entities) != TAGS.keys():
        raise ValueError("supply hospital, person and place alias lists")
    lookup = {}
    for category, aliases in entities.items():
        if not isinstance(aliases, list) or not aliases:
            raise ValueError("each entity category requires explicit aliases")
        for alias in aliases:
            if not isinstance(alias, str) or not canonical(alias) or "<" in alias or ">" in alias:
                raise ValueError("invalid alias")
            value = canonical(alias)
            if value in lookup and lookup[value] != TAGS[category]:
                raise ValueError("alias has conflicting types")
            lookup[value] = TAGS[category]
    pattern = "|".join(re.escape(a) for a in sorted(lookup, key=lambda x: (-len(x), x)))
    return re.compile(r"(?<!\w)(" + pattern + ")" + ENDING), lookup


def normalize_skeleton(text, compiled):
    if not isinstance(text, str) or not canonical(text) or "<" in text or ">" in text:
        raise ValueError("expected plain nonempty text, not pre-substituted anchors")
    pattern, aliases = compiled
    s = pattern.sub(lambda m: aliases[m.group(1)], canonical(text))
    s = DATES.sub("<DATE>", s)
    s = TIMES.sub(" <TIME>", s)
    s = NUMS.sub("<NUM>", s)
    return " ".join(s.split())


def grams(s):
    s = s.replace(" ", "")
    return {s[i:i + 3] for i in range(max(1, len(s) - 2))} if s else set()


def audit_split(train_texts, eval_texts, entities):
    compiled = compile_aliases(entities)
    train = {normalize_skeleton(t, compiled) for t in train_texts}
    held = [normalize_skeleton(t, compiled) for t in eval_texts]
    indices = [i + 1 for i, s in enumerate(held) if s in train]
    train_grams = set().union(*(grams(s) for s in train))
    ngrams = [grams(s) for s in held]
    return {"train_skeletons": len(train), "eval_count": len(held),
            "exact_skeleton_overlap": len(indices) / len(held) if held else None,
            "avg_3gram_overlap": sum(len(g & train_grams) / len(g) for g in ngrams) / len(held) if held else None,
            "leaked_row_numbers": indices[:50],
            "passed": bool(train and held and not indices)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("train", type=Path)
    p.add_argument("eval", type=Path)
    p.add_argument("--entities", type=Path, required=True)
    a = p.parse_args()
    try:
        report = audit_split(a.train.read_text(encoding="utf-8").splitlines(),
                             a.eval.read_text(encoding="utf-8").splitlines(),
                             json.loads(a.entities.read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError):
        print(json.dumps({"passed": False, "error": "invalid_input"}))
        return 2
    print(json.dumps(report))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
