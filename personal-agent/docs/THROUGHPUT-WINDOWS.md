# Throughput windows: host measurement contract

Run from repository root using the existing queue database, never a new ledger or a synthetic queue for operational metrics.

`PYTHONPATH=personal-agent/server python personal-agent/server/haru_throughput_windows.py --db /private/path/tasks.db --baseline-end BASELINE_UNIX_SECONDS --current-end CURRENT_UNIX_SECONDS --window-seconds 3600`

Equal, nonoverlapping windows; each is (end-window, end]. Choose observed windows of known uptime and comparable approved workload, record host and commit separately. Only lease-bound, queue-recorded review evidence matching current completion state is counted. Missing/malformed evidence invalidates the ratio; zero baseline is undefined. The observed ratio is not causal speedup, independent GitHub re-verification, canonical backlog acceptance, merge rate or deployment rate.

The tool uses one read-only SQLite snapshot, no credentials or provider calls, no queue mutations, no host wiring. Requires a separate authenticated host measurement to substantiate any fivefold development throughput claim. Never infer worker count from the configured maximum.
