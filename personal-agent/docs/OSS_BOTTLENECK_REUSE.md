# HARU OSS reuse: bottleneck-first integration
Do not copy unversioned upstream source trees or enable paid defaults. Reuse public package APIs and preserve license notices for any vendored code. These are optional candidate adapters, not installed runtime services.

| Bottleneck | Existing/upstream implementation | License | Status |
|---|---|---|---|
| Search | SearXNG https://github.com/searxng/searxng | AGPL-3.0 | PR83 explicit query path; service not provisioned |
| Browser DOM, forms, snapshots | Playwright Python https://github.com/microsoft/playwright-python | Apache-2.0 | PR84 adapter; dependency/browser installation pending |
| Natural-language browser navigation | browser-use https://github.com/browser-use/browser-use | MIT | evaluate after safe browser boundary; cloud/stealth disabled |
| Code editing | Aider https://github.com/Aider-AI/aider | Apache-2.0 | scheduler generate adapter; trusted sandbox launcher pending |
| General coding agent | OpenHands SDK https://github.com/OpenHands/software-agent-sdk | MIT | evaluate in disposable workspace only; no automatic external access |
| Multi-agent routing | existing oss_collaboration.py / LangGraph | existing dependency | reuse existing host graph, do not duplicate queue |
| Memory ranking | existing oss_memory_rank.py / Qdrant | existing dependency | preserve consent and scope gates |
| Queue, approval, test, publish | existing DurableQueue, BudgetedModelPatch, CodeRunner, exact CI | existing HARU | retain single authoritative gates |

Browser: use a host-controlled public HTML fetch port with strict egress restrictions, DNS/IP validation, no redirects, bounded responses, site policy checks; snapshots are untrusted. Playwright context parses HTML with JS disabled and all requests aborted. The bounded traversal follows only limited same-origin informational paths, not account actions. Signup preview binds form destination and schema; actual submission, credentials, confirmation and challenge handling remain unimplemented. User must approve exact site and action, and enter verification when required. Never bypass CAPTCHA, rate limits or website rules.
Coding: Aider CLI is reused unchanged, invoked only via verified disposable host launcher. Existing budget scheduler must reserve free route first. Local Ollama only; no Git commits by Aider, no remote calls, no credentials, no auto-test execution. Existing runner must verify, test and publish the returned exact file set. No launcher is installed by this candidate. Do not set provider entitlement based on model output.
Next: pin and hash-lock transitive dependencies, install isolated browser and coding worker, verify actual no-egress/local-only isolation, run browser fixture and Aider local smoke, connect through existing host scheduler, independent review. No deployment or signup performed.
