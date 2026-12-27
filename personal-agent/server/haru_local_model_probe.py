"""Read-only inventory check: no queue, model generation, or remote provider calls."""

import argparse
import json
import sys
from pathlib import Path

# The worker imports shared modules rooted at the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from haru_dev_service import MODEL_NAME, read_local_model_names


def probe(authors, reviewer):
    authors = tuple(dict.fromkeys(authors))
    if not authors or reviewer in authors or not all(
        isinstance(name, str) and MODEL_NAME.fullmatch(name)
        for name in (*authors, reviewer)
    ):
        raise ValueError("invalid or overlapping author/reviewer model configuration")
    try:
        installed = read_local_model_names()
    except (OSError, KeyError, TypeError, ValueError):
        return {"status": "ollama_unavailable", "available_authors": [],
                "missing_authors": None, "reviewer_available": None}
    available = [model for model in authors if model in installed]
    reviewer_available = reviewer in installed
    status = ("ollama_reviewer_missing" if not reviewer_available
              else "ready" if available else "ollama_author_missing")
    return {"status": status, "available_authors": available,
            "missing_authors": [model for model in authors if model not in installed],
            "reviewer_available": reviewer_available}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--author-model", action="append", required=True)
    parser.add_argument("--review-model", required=True)
    args = parser.parse_args()
    try:
        result = probe(args.author_model, args.review_model)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
