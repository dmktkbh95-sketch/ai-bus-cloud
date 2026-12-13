# OSS-200 P0 batch 01: Linux x86_64 / CPython 3.12.16

Input: PR #160 at `75452965ade9fbd08ec24f534f2ca5653dab0aa6`. This is evidence from a sparse copy of exact-head files, not full-repository CI or a production deploy.

| Candidate | Upstream | Result |
|---|---|---|
| OSS-044 | [Ruff](https://github.com/astral-sh/ruff) | 0.17.7 installed; fixed HARU lint command passed on the files present |
| OSS-051 | [pytest-xdist](https://github.com/pytest-dev/pytest-xdist) | 3.9.0 installed; existing factory xdist adapter ran 21 tests, 1 worker admitted |
| OSS-052 | [Hypothesis](https://github.com/HypothesisWorks/hypothesis) | 6.173.2 installed; catalog distribution properties passed |
| OSS-055 | [pytest](https://github.com/pytest-dev/pytest) | 9.2.0 installed; existing pytest <9 development input unchanged |
| OSS-056 | [coverage.py](https://github.com/nedbat/coveragepy) | 7.18.0 installed; new opt-in coverage adapter ran 21 tests, 76% combined line/branch coverage of the two queue modules |
| OSS-065 | [uv](https://github.com/astral-sh/uv) | Existing 0.13.13 reused; no host installation |

The candidate JSON remains disabled. Exact Python dependencies (including six transitive packages) resolved from PyPI, with a wheel-only, SHA-256-verified installation. Pinned PyPI metadata reported no non-withdrawn advisories for these 11 versions. This is not proof of absence of vulnerabilities. The earlier pytest 8.4.2 pin reported [GHSA-6w46-j5rx-g56g](https://github.com/advisories/GHSA-6w46-j5rx-g56g); that pin was not installed. This lock targets Linux Python 3.12 only.

Results: 26 pytest tests and 17 subtests, including existing queue regression; 21 unittest regressions; Ruff passed on the sparse input; adapter serial 0.666 s, xdist 0.617 s with 1 worker, coverage 0.781 s. Single runs, not statistically valid evidence of acceleration, and not a 24-hour throughput measurement.

Reproduce on a trusted isolated checkout with a disposable venv and explicit PyPI index:
```bash
uv venv --python 3.12 .oss-p0-venv
uv pip sync --python .oss-p0-venv/bin/python --only-binary :all: --require-hashes --index-url https://pypi.org/simple docs/haru-oss-200/p0-linux-py312.lock
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .oss-p0-venv/bin/python -m pytest -q docs/haru-oss-200/test_plan_inventory.py haru-tools/tests/test_factory_oss_p0.py personal-agent/tests/test_durable_task_queue.py
.oss-p0-venv/bin/python haru-tools/factory_oss.py coverage
```

Mac was offline and EC2 installation unverified. No model/API calls, paid actions, runtime board updates, queue admission, branch merge, or deployment. Full CI and independent repository review are separate verification stages.
