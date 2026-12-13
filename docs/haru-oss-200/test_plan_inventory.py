import json
from pathlib import Path

from hypothesis import given, settings, strategies as st
import pytest

from plan_inventory import plan

ROOT = Path(__file__).resolve().parent


def catalog():
    return json.loads((ROOT / "candidates.json").read_text(encoding="utf-8"))


def test_catalog_loads_all_inactive_candidates():
    assert len(plan(catalog())) == 200


@settings(max_examples=24, database=None, derandomize=True)
@given(st.integers(min_value=0, max_value=199))
def test_rejects_category_distribution_drift(index):
    doc = catalog()
    doc["entries"][index]["category"] = "unexpected-category"
    with pytest.raises(ValueError, match="category distribution"):
        plan(doc)


@settings(max_examples=24, database=None, derandomize=True)
@given(st.integers(min_value=0, max_value=199))
def test_rejects_priority_distribution_drift(index):
    doc = catalog()
    entry = doc["entries"][index]
    entry["priority"] = "P0" if entry["priority"] != "P0" else "P1"
    with pytest.raises(ValueError, match="priority distribution"):
        plan(doc)
