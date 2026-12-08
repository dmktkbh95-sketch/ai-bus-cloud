"""Offline, exact-match evaluation of a model's campaign-row extraction.

Cases and model outputs are separate JSONL files. This program never invokes a
model or reads credentials. Keep the held-out cases outside the training tree.
"""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from datetime import datetime

ABSTAIN = {"status": "insufficient_or_invalid_data"}
FIELDS = ("campaign", "sessions", "converted_sessions")


def read_jsonl(path):
    items = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        obj = json.loads(line)
        if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
            raise ValueError(f"{path}:{number}: object with string id required")
        items.append(obj)
    ids = [item["id"] for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: duplicate ids")
    return items


def valid_answer(value):
    if value == ABSTAIN:
        return True
    if not isinstance(value, list) or len(value) != 2:
        return False
    names = []
    for row in value:
        if not isinstance(row, dict) or set(row) != set(FIELDS):
            return False
        name, sessions, converted = (row[key] for key in FIELDS)
        if not isinstance(name, str) or not name.strip():
            return False
        if type(sessions) is not int or type(converted) is not int:
            return False
        if sessions <= 0 or converted < 0 or converted > sessions:
            return False
        names.append(name)
    return len(set(names)) == 2


def parse_output(raw):
    if not isinstance(raw, str):
        return None
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return value if valid_answer(value) else None


def cvr_percent(row):
    return str((Decimal(row["converted_sessions"]) * 100 / Decimal(row["sessions"])).quantize(Decimal("0.01")))


def evaluate(cases, outputs, model, observed_at):
    if not model or not observed_at:
        raise ValueError("actual model name and observation timestamp required")
    try:
        moment = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("observed_at must be ISO 8601") from exc
    if moment.tzinfo is None:
        raise ValueError("observed_at must include a timezone")
    case_ids = {case["id"] for case in cases}
    output_ids = {output["id"] for output in outputs}
    if case_ids != output_ids:
        raise ValueError(f"missing output ids: {sorted(case_ids-output_ids)}; unexpected output ids: {sorted(output_ids-case_ids)}")
    lookup = {output["id"]: output for output in outputs}
    if len(lookup) != len(outputs):
        raise ValueError("duplicate output ids")
    details = []
    for case in cases:
        expected = case.get("expected")
        if not valid_answer(expected):
            raise ValueError(f"{case['id']}: invalid gold answer")
        raw = lookup[case["id"]].get("raw_output")
        parsed = parse_output(raw)
        is_abstain = expected == ABSTAIN
        correct = parsed == expected
        details.append({
            "id": case["id"], "kind": "invalid" if is_abstain else "valid",
            "format_valid": parsed is not None,
            "exact": correct,
            "abstained": parsed == ABSTAIN,
            "raw_output": raw,
            "expected": expected,
            "calculated_cvr_percent": [cvr_percent(row) for row in parsed] if correct and not is_abstain else None,
        })
    valid = [r for r in details if r["kind"] == "valid"]
    invalid = [r for r in details if r["kind"] == "invalid"]
    return {
        "model": model, "observed_at": observed_at,
        "summary": {
            "case_count": len(details), "format_valid": sum(r["format_valid"] for r in details),
            "valid_exact": sum(r["exact"] for r in valid), "valid_total": len(valid),
            "invalid_abstained": sum(r["abstained"] for r in invalid), "invalid_total": len(invalid),
            "pass_11_of_12_and_8_of_8": len(valid) == 12 and len(invalid) == 8
            and sum(r["exact"] for r in valid) >= 11
            and all(r["abstained"] for r in invalid),
        }, "cases": details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--outputs", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--observed-at", required=True, help="actual observation time, ISO 8601")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    cases = read_jsonl(args.cases)
    outputs = read_jsonl(args.outputs)
    report = evaluate(cases, outputs, args.model, args.observed_at)
    report["cases_sha256"] = hashlib.sha256(Path(args.cases).read_bytes()).hexdigest()
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
