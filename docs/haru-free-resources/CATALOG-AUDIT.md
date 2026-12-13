# Catalog analytics adapter verification

Exact incoming catalog: #163 at `0a8eacba9b85080585985f7c3bc47c645177c7b1`. On Linux x86_64 / Python 3.12, installed [DuckDB 2.0.1](https://pypi.org/project/duckdb/2.0.1/) (MIT) in an isolated venv using public PyPI wheels and SHA-256 lock verification. Reviewed [upstream advisories](https://github.com/duckdb/duckdb/security/advisories); this pin is newer than the fixes listed for the reviewed release advisories. This is not a comprehensive security clearance.

Reused Python's SQLite 3.53.1; did not install a second steady-state backend. Both engines produced exactly 1,200 rows / 1,197 identities after three reviewed alias collapses, retaining original discovery counts. This is not a claim of full semantic deduplication or verified integrations. Ten local tests passed including cross-engine parity. In five warm process samples per backend, median elapsed catalog validation + ingest + query was 3.41 ms SQLite and 236.98 ms DuckDB; keep SQLite as default at this size. Do not extrapolate to larger workloads. No persistent DB, remote queries, user-provided SQL, provider calls, or runtime changes. DuckDB external access and automatic extension install/load are disabled; those settings were read back as false.

```
uv venv --python 3.12 .audit-venv
uv pip sync --python .audit-venv/bin/python --index-url https://pypi.org/simple --require-hashes --only-binary :all: docs/haru-free-resources/duckdb-py312.lock
.audit-venv/bin/python -m unittest discover -s docs/haru-free-resources -p 'test_*.py'
.audit-venv/bin/python docs/haru-free-resources/catalog_audit.py --backend duckdb
```
