# Author acceleration OSS toolkit

Aider compact edits are already present in staging. This change adds optional
Tree-sitter and ast-grep source indexing, private numeric DiskCache metrics, and
synthetic Ollama/SGLang/LiteLLM comparison. No runtime package installation,
cloud provisioning, inference, deployment, or default backend switch.

## Installation and execution
Use a dedicated reviewed development environment and a hash-locked dependency
file generated from `haru-tools/requirements-author-oss.in`. Keep the existing
Aider installation separate and use its existing scope/approval gate.
Use a separate isolated environment for SGLang and LiteLLM, with all external
network access denied, no credentials, no remote model downloads, no fallbacks,
and an explicitly verified existing compatible local GPU/model. Start neither
server until resources and costs have been checked. Use the example LiteLLM
configuration only after reviewing the installed proxy version and no-egress
policy. The model alias must match the actual local SGLang deployment.

Local synthetic benchmark (only inside a verified offline sandbox):
```
python haru-tools/local_author_benchmark.py ollama --model LOCAL_MODEL --verified-no-egress
python haru-tools/local_author_benchmark.py sglang --model LOCAL_MODEL --verified-no-egress
python haru-tools/local_author_benchmark.py litellm --model haru-local-sglang --verified-no-egress
```

Use identical model weights, prompts, concurrency, context length and resources
for a fair warm/cold comparison. The fixture checks connectivity and output only;
it does not measure end-to-end author quality. No production activation until
scope safety, independent review, full regression, and actual author throughput
have been verified. No paid GPU provisioning or external APIs.
