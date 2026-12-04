# AI PLAYBOOK — ROAS vs contribution gate

Source: actual Gemini response reported by Buddy in the private Drive DISC-RESUME-20261204-01 record. This example is synthetic and not company data. The tool is deterministic; no external AI calls are needed.

ROAS 300% → 400%, attributed revenue KRW 3,000,000 → 2,000,000 implies ad spend KRW 1,000,000 → 500,000. If the same pre-ad contribution margin m applies to both periods, new minus old contribution is 500,000 − 1,000,000 × m. At m = 50% they tie. Below 50% new contribution is greater; above 50% old contribution is greater.

| Assumed pre-ad margin | Old contribution | New contribution | New minus old |
|---|---:|---:|---:|
| 40% | 200,000 | 300,000 | +100,000 |
| 50% | 500,000 | 500,000 | 0 |
| 60% | 800,000 | 700,000 | -100,000 |

Run: `python contribution_guard.py --old-revenue 3000000 --old-spend 1000000 --new-revenue 2000000 --new-spend 500000 --margin 0.4`.

Do not infer causality or marginal ROAS from period aggregates. Real use requires comparable attribution windows, net sales, returns, product mix, fulfillment and fees; differing contribution margins need separate calculations. Do not infer incremental profitability from attributed revenue. Any spending decision is outside this tool. When margin is unknown, withhold recommendation. Validate offline via unittest.

Product application: add to GA4 toolkit as optional profit diagnostic, not a replacement for existing reporting. No public posting or product changes made here.
