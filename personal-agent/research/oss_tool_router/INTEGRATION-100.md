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
