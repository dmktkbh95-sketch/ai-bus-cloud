"""Optional Hypothesis invariant tests: run only with the factory tool venv."""
import sys
from pathlib import Path
from hypothesis import given, settings, strategies as st
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from factory_acceleration import capacity, GIB

@settings(max_examples=100, derandomize=True, database=None)
@given(st.integers(1, 20), st.integers(1, 128), st.integers(0, 256*GIB))
def test_factory_capacity_respects_resource_limits(requested, cpus, memory):
    count = capacity(requested, cpus, memory)
    assert 0 <= count <= requested
    assert count <= max(1, cpus - 1)
    assert count == 0 or GIB + count * (3*GIB//2) <= memory
