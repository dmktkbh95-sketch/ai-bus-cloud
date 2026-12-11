# Faster integration inventories: three follow-up improvements
1. Read the open PR list, target snapshot, exact-head CI list and review state with a bounded 1–4 worker pool before scanning files. Preserve final target snapshot check and fail on incomplete reads. Metadata elapsed time is recorded separately.
2. Replace repeated pairwise path set construction and transitive edge cross-products with one inverted path index and per-root reachability. Preserve sorted conflict results; reject cyclic dependencies. Randomized offline differential test compares with the old algorithm.
3. Include rename source and destination in conflict inventory, preventing an old path from being overlooked. Missing rename source fails closed.
No changes to independent review, CI, staging or deployment gates. Four offline tests, including real thread overlap and failure behavior. Live speed is not measured; no external calls by tests.
