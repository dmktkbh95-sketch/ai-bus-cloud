# HARU autonomous development: OSS and all eligible model routes
## Applied
Existing ai_team_dispatch queue now supports opt-in refill of one outstanding synthetic development assignment per currently registered and independently verified zero-cost model route. Task selection favors under-covered tasks; dispatch rotates providers rather than letting one provider monopolize the cap. Existing reservation callback and maximum four calls per tick remain mandatory. No new queue, no provider activation, no credential access, no retries of uncertain calls. Call `collab_tick(..., refill=True, max_calls=4)` only in the existing single quota authority process. This is not a claim that that process has been deployed or that credentials/free entitlement exist. Synthetic candidate responses are not implementation or independent review evidence.
## Additional upstream coding tools
- Codex CLI: https://github.com/openai/codex ; local Ollama or LM Studio via --oss. Reference https://learn.chatgpt.com/docs/cli/reference .
- OpenCode: https://github.com/anomalyco/opencode ; headless run API https://opencode.ai/docs/cli .
- goose: https://github.com/aaif-goose/goose ; local model provider https://goose-docs.ai/docs/getting-started/providers/ .
- Keep existing Aider and OpenHands candidates, LangGraph orchestration, DurableQueue, budget ledger, exact-head CI.
Use these tools only with reviewed/pinned binaries, disposable scoped workspaces, no credentials, independently verified egress restrictions, no remote model fallback or automatic commits. Do not install or launch every agent simultaneously on a resource-constrained Mac. Upstream documentation confirms interfaces, not deployment. Select a tool after measuring actual successful patch throughput and memory; keep existing independent tests and reviewer.
## Next integration
Bind refill to the actual existing quota authority loop after reviewing that host's code and verifying its quota reservation; do not introduce a second authority. Route genuine approved task patches only through the existing BudgetedModelPatch/CodeRunner host boundary. No paid API, external email, deployment, main merge or policy bypass. 
