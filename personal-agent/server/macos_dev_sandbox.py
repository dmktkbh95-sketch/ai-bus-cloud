"""Offline, read-only test execution for local macOS validation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def _trusted_python():
    prefix = Path(sys.base_prefix).resolve()
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    expected = Path("/Library/Frameworks/Python.framework/Versions") / version
    python = Path(sys.executable).resolve()
    if (sys.platform != "darwin" or prefix != expected
            or python != prefix / "bin" / f"python{version}"
            or not Path("/usr/bin/sandbox-exec").is_file()):
        raise RuntimeError("macos_sandbox_unavailable")
    return prefix, python


def _run(worktree, script, args=(), timeout=10):
    prefix, python = _trusted_python()
    worktree = Path(worktree).resolve(strict=True)
    launcher = prefix / "Resources/Python.app/Contents/MacOS/Python"
    quote = lambda path: json.dumps(os.fspath(path), ensure_ascii=False)
    with tempfile.TemporaryDirectory(prefix="haru-test-") as directory:
        scratch = Path(directory).resolve()
        if scratch.is_relative_to(worktree):
            raise RuntimeError("macos_sandbox_scratch_inside_worktree")
        profile = f"""(version 1)
(deny default)
(allow process-exec (literal {quote(python)}) (literal {quote(launcher)}))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* (literal "/") (subpath "/System/Library") (subpath "/usr/lib"))
(allow file-read* (subpath {quote(prefix)}) (subpath {quote(worktree)}) (subpath {quote(scratch)}))
(allow file-read* (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random"))
(deny file-read-data (subpath {quote(worktree / ".git")}))
(allow file-write* (subpath {quote(scratch)}))
(deny network*)
"""
        return subprocess.run(
            ["/usr/bin/sandbox-exec", "-p", profile, str(python), "-I", "-B", "-c",
             script, *args],
            cwd=worktree,
            env={"HOME": str(scratch), "TMPDIR": str(scratch), "PATH": "/usr/bin:/bin"},
            text=True, capture_output=True, check=True, timeout=timeout,
        )


def probe(worktree):
    _run(worktree, "import unittest")


def run_tests(worktree, harness, pattern):
    return _run(worktree, harness, ("-s", "personal-agent/tests", "-p", pattern), timeout=180)
