"""Include the two standalone offline research suites in root unittest discovery.

No runtime registration, model calls, or workflow/permission changes.
"""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent / "personal-agent" / "tests"


def load_tests(loader, tests, pattern):
    for name in ("test_symbolic_reasoning", "test_neural_eval_integrity"):
        spec = importlib.util.spec_from_file_location("haru_offline_" + name, ROOT / (name + ".py"))
        if spec is None or spec.loader is None:
            raise ImportError(name)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        tests.addTests(loader.loadTestsFromModule(module))
    return tests
