"""Local optional relevance ordering of already approved memory items.
No network, persistence, scope expansion, new consent, or model execution.
"""
import os
import re

def enabled():
    return os.environ.get("HARU_OSS_MEMORY_RANK") == "1"

def rank(items, query):
    original = list(items)
    if not enabled() or not isinstance(query,str) or not query.strip():
        return original
    if os.environ.get('HARU_OSS_MEMORY_BACKEND') == 'qdrant':
        try:
            from oss_collaboration import rank_approved
            return rank_approved(original, query)
        except Exception:
            return original
    try:
        from rapidfuzz import fuzz
    except ImportError:
        return original
    q = query[:2000].casefold()
    # Rank only within the existing consent-filtered candidate set.
    # Tie order is the existing recency order; no item is added or dropped.
    try:
        scores = [float(fuzz.WRatio(q,str(item.get("body",""))[:300].casefold()))
                  for item in original]
        return [original[i] for i in sorted(range(len(original)),key=lambda i:-scores[i])]
    except Exception:
        return original
