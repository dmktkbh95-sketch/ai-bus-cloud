# AI-BUS Cloud

Independent Python 3.11+ runner for Claude, Gemini, Groq, OpenRouter and optional OpenAI.
No external dependencies, no automatic paid calls, no connection to company data.
This is the provider execution layer, not a deployed service or a connection to ChatGPT subscription sessions.

## Setup (private repository)

Use [Actions secrets and variables](https://github.com/dmktkbh95-sketch/ai-bus-cloud/settings/secrets/actions).
Create each API key as a secret and each model ID as a repository variable.
Do not paste API keys into GitHub files, chat, Google Drive or logs.
Use provider-console model IDs for your account; no model IDs are silently assumed.

| Provider | Secret | Variable |
| --- | --- | --- |
| Claude | ANTHROPIC_API_KEY | ANTHROPIC_MODEL |
| Gemini | GEMINI_API_KEY | GEMINI_MODEL |
| Groq | GROQ_API_KEY | GROQ_MODEL |
| OpenRouter | OPENROUTER_API_KEY | OPENROUTER_MODEL |
| OpenAI | OPENAI_API_KEY | OPENAI_MODEL |

OpenAI API billing is separate from ChatGPT Plus. OpenRouter can route prompts to third parties.
Only submit public or authorized non-sensitive material. Do not use company assets/customer data.
Set provider-side spending limits where supported; token limits are not guaranteed monetary budgets.

## Run

Export the above settings as environment variables for local use. Inspect configuration without
disclosing values or making requests:

    python ai_bus.py --status
    python -m unittest -v

Explicit live call (potentially billable):

    printf 'Compare three ideas for an anonymous marketing newsletter.' | python ai_bus.py --live --providers claude gemini groq openrouter --max-tokens 512

Add an explicit synthesis provider (one extra paid request, only if two or more succeed):

    printf 'Compare three ideas for an anonymous marketing newsletter.' | python ai_bus.py --live --providers claude gemini groq --judge claude --max-tokens 512

JSON output: run ID, UTC creation time, provider/model, actual text, elapsed time, token usage,
stop reason, per-provider success/error and optional synthesis. Partial failures remain visible;
nonzero exit signals at least one failure. Missing credentials fail closed. No retry, no silent fallback.
Output is sensitive if the input is sensitive; store only in an approved private location.
The model answers are not external fact verification and synthesis is not authoritative.

## GitHub Actions

Offline CI uses mock responses only. Manual provider smoke checks one configured provider
using a fixed nonsensitive prompt. It is not scheduled and does not print raw model replies.
A successful smoke means a nonempty actual text response was parsed; it is not a quality test.

## Next integration boundary

An approved AI-BUS queue worker can invoke this CLI with an explicit provider allowlist and
write its JSON result to a separate private result queue, carrying the original job ID
in its own envelope. Drive queue, persistent deduplication, cross-run budget enforcement,
and deployment are not implemented here. Do not mark a provider connected until a live smoke succeeds.

## Portfolio library (private drafts)

- [Creator Crew 2026 — From Content to Commerce](portfolio/columbia-creator-crew-2026/README.md): redacted case study, experience engineering, and archive handoff. No automatic publication; independent recovery is still unverified.
