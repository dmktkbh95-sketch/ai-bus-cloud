# HARU factory scale — staged OSS adoption

This is a development-only, opt-in toolchain. No model/provider expansion, paid
API calls, cloud provisioning, emails, production deployment, or merge permission
changes. Keep existing required CI and independent review gates.

## Factory sizing and speculative integration

- Existing offline CI remains the baseline (2 workers). The new isolated lane
  supports a requested 1–20 workers, capped by observed CPU and available memory;
  unknown memory falls back to at most two workers. Run in an isolated runner:
  `python haru-tools/factory_acceleration.py capacity --workers 20`
  and `python haru-tools/factory_acceleration.py test --workers 20`.
- Git merge-tree (Git 2.38+) performs local conflict preflight. Inspired by
  Zuul dependent pipelines, the new batch command builds ordered speculative
  prefix commits, removes already-included ancestry, and stops on conflicts.
  It never pushes or changes refs. Use a trusted isolated clone with fetched
  approved SHA inputs only:
  `python haru-tools/factory_acceleration.py batch --repo /path/to/isolated-clone --base BASE_SHA HEAD_SHA ...`
  Each emitted candidate still needs full exact-tree CI and independent review.
  Do not infer approval from ancestry or successful preflight.
- Enable Git rerere only in the isolated integration clone, not globally:
  `git config --local rerere.enabled true` and
  `git config --local rerere.autoupdate false`.
  Inspect every reused resolution before staging it. The speculative command
  deliberately disables rerere and does not auto-resolve conflicts.

## Isolated OSS install recipe (owner-operated, no global changes)

Requires existing Python 3.11+, Git 2.38+, uv and Go (for actionlint).
Install uv via the official instructions if absent:
https://docs.astral.sh/uv/getting-started/installation/
Use a clean private development clone, a dedicated venv outside the repo, and
a reviewed hash lock. Do not install into the running HARU service or expose
credentials to these tools.

```sh
VENV="$HOME/.haru-factory-tools"
uv venv "$VENV" --python 3.11
uv pip compile haru-tools/requirements-factory.in --generate-hashes \
  -o "$VENV/requirements.lock"
# Review resolved versions, sources, license and hashes before running:
uv pip sync --python "$VENV/bin/python" --require-hashes "$VENV/requirements.lock"
GOBIN="$VENV/bin" go install github.com/rhysd/actionlint/cmd/actionlint@v1.7.11
```

## Tool execution plan

- Ruff: `"$VENV/bin/ruff" check --select E9,F63,F7,F82 haru-tools personal-agent/server`.
  New findings are reviewed; no mass auto-fixes.
- actionlint: `"$VENV/bin/actionlint"`. zizmor:
  `"$VENV/bin/zizmor" --offline .github/workflows`. No auto-fixes.
- pytest-xdist: on known isolated unittest-compatible modules only, explicitly
  enable the xdist plugin and disable automatic third-party plugin loading.
  Begin with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$VENV/bin/python" -m pytest -p xdist.plugin -n 2 --dist loadfile personal-agent/tests/test_durable_task_queue.py`.
  Expand only after serial/parallel collection and PASS parity.
- pytest-split: record durations on approved isolated tests; split by measured
  duration into non-overlapping shards, require complete collected-node coverage
  and every shard PASS before promotion. Do not mix with xdist until measured.
- pytest-testmon: use in author feedback only, on an isolated checkout. Final
  integration always runs the original full CI; testmon is never approval evidence.
- Hypothesis: write property tests for queue lease identity, cancellation and
  resource budget invariants; run offline with fixed replay evidence. New tests
  require independent review before inclusion in the release gate.
- OpenTelemetry SDK: local console-only spans for each stage with numeric duration
  and success flag. No OTLP, raw prompts, tokens, personal data or network exporter.
  Wire to telemetry after local verification. Existing board remains unchanged.
- Zuul: reuse dependent/speculative pipeline design without provisioning an
  entire Zuul control plane (scheduler, merger, executor, ZooKeeper). Full Zuul
  installation requires separate infrastructure capacity and owner authorization.

## Verification and capacity policy

Use the same tested tree, test collection, interpreter and resource limits when
comparing serial versus parallel runs. Record wall time, module count, executed,
skipped and failed test counts, and completed integrations per hour. No 5x claim
until measured end-to-end. Keep a single serialized staging promotion lane and
parallelize only review/testing of disjoint candidates. Stop at first conflict,
unknown state, resource pressure or budget limit. No automatic production rollout.

References: https://zuul-ci.org/docs/zuul/latest/gating.html ;
https://git-scm.com/docs/git-merge-tree ; https://git-scm.com/docs/git-rerere ;
https://pytest-xdist.readthedocs.io/en/stable/distribution.html ;
https://jerry-git.github.io/pytest-split/ ; https://www.testmon.org/local/ ;
https://github.com/astral-sh/ruff ; https://docs.astral.sh/uv/ ;
https://hypothesis.readthedocs.io/ ; https://github.com/rhysd/actionlint ;
https://docs.zizmor.sh/ ; https://opentelemetry.io/docs/languages/python/ .

## Measured Linux quick preflight (2026-12-13)

The reviewed wheel lock is a candidate for an isolated Linux x86_64 / CPython 3.12 lab.
It does not replace the general dependency input, change managed hosts, or install
actionlint. Use the official PyPI index and require hashes; install in a throwaway venv.

```sh
uv pip sync --default-index https://pypi.org/simple --require-hashes --only-binary :all: \
  --python "$VENV/bin/python" haru-tools/requirements-factory-linux-py312.lock
"$VENV/bin/python" haru-tools/factory_oss.py preflight
```

The new optional preflight runs Ruff before the existing 25-test serial queue module
and stops immediately on a lint failure. It is not full CI or merge approval.
Four alternating runs on a runner capped at one worker: median serial 0.290 s,
xdist 0.516 s, two split shards 0.555 s total. Measured split selection was disjoint
(14 + 11 = 25). Do not enable these slower modes for this small suite. testmon ran
25 tests when cold and zero after no changes; use it only for author feedback.
Local OpenTelemetry emits numeric spans only. Run the normal required CI unchanged.
