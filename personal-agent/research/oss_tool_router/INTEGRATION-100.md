# HARU 100-component integration pilot

Run from this directory on the intended host:

    python -B oss_inventory.py
    python -B oss_smoke.py
    python -B -m unittest -v test_oss_inventory

Inventory is intentionally non-activating. Detection does not prove usable
service, model, credentials, license, runtime wiring or compatibility. The eight
new read-only adapters use only synthetic in-memory data. The existing browser
and speech fixtures remain available. Nothing is enabled in the production
server, and no user files or paid providers are accessed.

Priority order from existing HARU decisions: local Qwen/Ollama, Docling,
Mem0/Letta, Open WebUI, OpenClaw/Hermes/OpenHands, LangGraph,
Playwright/Browser Use, MCP and personal Google Workspace MCP, Qdrant,
whisper.cpp/Whisper/Piper. Each new production adapter requires exact upstream
identity, version/hash, license review, host capability check, scoped resource
authorization, resource and timeout limits, a fixture test and actual local
end-to-end proof. Mutations must use the existing HARU approval/effect contract.
No shell, arbitrary network destination, arbitrary path or credential access
from model-generated tool proposals. No unattended package installation.
Do not mark catalog items as connected on discovery alone.

Next: merge or port the already reviewed document and Open WebUI pilots into
one integration branch, then implement local host adapters with separate
dependency environments. Use heavier models when the host can support them;
do not silently substitute a smaller model. Keep competing inference engines,
agent frameworks and vector stores optional instead of launching all at once.

## Local service pilot

Host-only HTTP adapters cover Ollama, llama.cpp, vLLM, MLX-LM, Qdrant and
Open WebUI. Only explicit loopback ports and fixed API paths are used.
No redirects, cloud fallback, credential inheritance or vector mutations.
Host must independently establish egress blocking and model provenance.
Example (only after those conditions are satisfied):

    python -B oss_local_services.py Ollama --port 11434 --confirm-local-egress-blocked
    python -B oss_local_services.py Ollama --port 11434 --fixture-model qwen:14b --confirm-local-egress-blocked

The example model is not installed automatically and must match an installed
model ID exactly. No small-model fallback. The service response check is not
a quality benchmark. The adapter is not a production server route.

    python -B -m unittest -v test_oss_batch test_oss_local_services
    python -B oss_batch.py --coverage

Coverage: 10 router fixtures + 41 host fixtures + six service adapters
(Qdrant overlaps), 56 unique catalog entries with code. All new verification
is pending execution; code presence is not an operational connection.

## Full catalog entrypoint

    python -B oss_unified.py --catalog
    python -B -m unittest -v test_oss_unified test_oss_batch test_oss_local_services

All 100 names now have an explicit route: 10 router fixtures, 55 library
fixtures, 6 CLI functional fixtures, 13 CLI discovery checks, 6 local HTTP
service adapters, 3 host service routes and 8 MCP gateway contracts.
Qdrant is in two categories. The previous 56-entry coverage statement is
historical, superseded by this registry.

Example isolated host check (only after dependency, license, version,
provenance and actual egress isolation are independently reviewed):

    python -B oss_unified.py --name Git --mode cli_fixture --confirm-local-egress-blocked
    python -B oss_unified.py --name Qwen --mode host_service --port 11434 --model qwen:14b --confirm-local-egress-blocked

For OpenClaw, Hermes Agent, OpenHands, Letta, Google Workspace MCP, Mem0,
PaddleOCR and PyAutoGUI, the MCP route is a client contract only. Each
requires an independently implemented and reviewed loopback gateway; this
PR does not supply those gateways or assert upstream native MCP support.
It lists expected tool names, never calls them. CLI discovery does not
prove functionality. Library fixtures may only test types or configuration.
No fixture result proves production authorization or real model quality.
All execution remains opt-in by the host, not by the model. No automatic
installation or live verification occurred in this change.

## Opt-in runtime wiring

Document extraction: `HARU_OSS_DOCUMENTS=1` enables actual pypdf,
python-docx, openpyxl and python-pptx parsers on the existing attachment
path. Install reviewed versions in the HARU environment first. The
attachment ownership rules and context cap remain in place. Prior CI
run 47572142830 passed the document and unified contracts.

Local model selection: `HARU_REQUIRE_CONFIGURED_MODEL=1` prevents auto
selection of a different installed Ollama model if OLLAMA_MODEL is absent.
For a separate already running local server, configure
HARU_OSS_LOCAL_ENGINE=llama_cpp (or vllm or mlx_lm),
HARU_OSS_LOCAL_PORT, HARU_OSS_LOCAL_MODEL and
HARU_OSS_LOCAL_EGRESS_BLOCKED=1 only after independent egress verification.
Select that exact provider explicitly in the HARU API. No auto fallback.
The compatible route buffers a completed response; not native streaming.
The server-side choice is explicit; Android/UI selector not added here.
No actual weights or real backend were started in this change.

Memory: HARU_OSS_MEMORY_RANK=1 optionally uses RapidFuzz to reorder
the already selected consent-approved memories, with no added records,
external transfer or persistence. Without the dependency, order is unchanged.

All flags default off. Runtime CI uses a synthetic loopback server, not
actual LLM weights. Do not enable on a shared or production host before
dependency and egress review, CI and a real local model test.

## Native agent and memory clients

Five services now also have native host-side API routes, independently of the
generic MCP gateway contracts. OpenClaw and Hermes use /v1/models; OpenHands
uses its local agent-server OpenAPI schema; Letta lists agent metadata; Mem0
uses the OSS REST API (not hosted Platform paths) with a fixed synthetic scope.

    python -B oss_unified.py --name "Hermes Agent" --mode native_inspection --port 8642 --confirm-local-egress-blocked

This is an operator-only check, not an automatic agent execution. Use a
disposable host with network egress independently blocked, no personal data,
no mounted production files and reviewed versions. Tokens, if needed, are
read from HARU_OPENCLAW_TOKEN, HARU_HERMES_TOKEN, HARU_OPENHANDS_TOKEN,
HARU_LETTA_TOKEN or HARU_MEM0_TOKEN (never commit them).

The separate oss_native_agents.py entrypoint can run a fixed synthetic agent
turn on OpenClaw/Hermes with both --confirm-disposable-isolated-host and
--allow-synthetic-agent-turn plus --fixture-model. Upstream agent tools must
already be disabled and model/provider locality established by the operator.
A flag is not a sandbox. Mem0 synthetic search is also explicit.
OpenHands execution and Letta message/memory writes are not implemented.
No actual upstream service or personal host was contacted in this change.

References:
- https://docs.openclaw.ai/gateway/openai-http-api
- https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server
- https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-agent-server/openhands/agent_server/README.md
- https://docs.letta.com/api/resources/agents
- https://github.com/mem0ai/mem0/blob/main/docs/open-source/features/rest-api.mdx
