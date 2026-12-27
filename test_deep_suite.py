"""CI bridge for the function-style ``*_deep.py`` test modules.

Why this exists: the deep tests (Gemini deep10 cycles + credential policy)
are plain ``def test_*()`` functions with bare asserts, not
``unittest.TestCase`` subclasses. ``python -m unittest`` therefore collects
zero tests from them even when discovery reaches the files, and CI
(.github/workflows/ci.yml) only names a few explicit modules under
personal-agent/tests, so the deep modules never ran in CI at all.

The GitHub App used for pushes has no ``workflows`` permission, so ci.yml
cannot be edited from here. Instead this module lives at the repository
root, where CI's first step (``python -m unittest -v``) discovers it, and
it re-exports every deep test function as a real unittest test method.

Fail-closed: if no deep files are found, or any deep file contributes no
test functions, collection raises instead of silently passing with zero
tests -- the exact failure mode this bridge exists to prevent.
"""

import importlib.util
import inspect
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEEP_DIRS = (ROOT, ROOT / "personal-agent" / "tests")


def _deep_files():
    files = []
    for directory in DEEP_DIRS:
        files.extend(sorted(directory.glob("test_*_deep.py")))
    return files


def _load(path):
    # Unique module name per file so same-stem modules cannot shadow.
    name = "deep_suite_" + "_".join(path.relative_to(ROOT).with_suffix("").parts)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load deep test module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _collect():
    files = _deep_files()
    if not files:
        raise RuntimeError("no *_deep.py test files found; deep suite is empty")
    collected = []
    for path in files:
        module = _load(path)
        functions = [
            (name, obj)
            for name, obj in sorted(vars(module).items())
            if name.startswith("test_")
            and inspect.isfunction(obj)
            and obj.__module__ == module.__name__
        ]
        if not functions:
            raise RuntimeError(f"{path} contributes no test_* functions")
        for name, obj in functions:
            if inspect.signature(obj).parameters:
                raise RuntimeError(
                    f"{path}:{name} takes parameters; deep tests must be "
                    "zero-argument (no pytest fixtures in CI)"
                )
            collected.append((path, name, obj))
    return collected


class DeepSuiteTests(unittest.TestCase):
    """One generated test method per deep test function (see below)."""


for _path, _name, _func in _collect():
    _method_name = "test__{}__{}".format(
        "_".join(_path.relative_to(ROOT).with_suffix("").parts), _name
    )

    def _make(func):
        def _run(self):
            func()

        return _run

    setattr(DeepSuiteTests, _method_name, _make(_func))

del _path, _name, _func, _method_name, _make

if __name__ == "__main__":
    unittest.main()
