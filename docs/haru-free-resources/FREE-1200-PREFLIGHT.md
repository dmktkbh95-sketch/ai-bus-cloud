# FREE-1200: offline public-offer evidence

The exact #162 catalog contains 1,000 candidates plus #160's 200. The public offers file verifies today's public descriptions for 12 indexed entries and 3 supplemental services (Codex SDK, Antigravity, and GitHub Actions). Supplemental entries do not increase the catalog total. No personal account, route, remaining credits, licensing, or hard spending limit is certified. See `priority_offers.json` for official sources.

The read-only CLI emits a board-ready JSON snapshot and can compare two reviewed public-offer snapshots. Missing telemetry stays null. It does not update the running board, replace the provider quota ledger, launch workers, call external APIs, or authorize any execution. Source review dates older than 14 days or after the snapshot date are not counted as current.

Reuse existing backlog rather than dispatch from this catalog: Gemini H300-111–115, Cloudflare H300-141–145, OpenRouter H300-146–150, shared route selection H300-156–160, quota ledger H300-206–210 and budget enforcement H300-291–295. Search tools are H300-186–190 / UX-18, not model slots. Observability belongs under H300-231–235 and 266–270. Product aliases preserve all original source rows; hosted and self-hosted alternatives do not share entitlements by default.

Verified offline on Linux with Python 3.12: original catalog validation passed, six unit tests passed, and existing jq successfully validated the emitted snapshot. No new account, API calls, paid spend, operating changes, or autonomous dispatch.

```
python -m unittest discover -s docs/haru-free-resources -p 'test_free_preflight.py' -v
python docs/haru-free-resources/free_preflight.py --as-of 2026-12-13
```
