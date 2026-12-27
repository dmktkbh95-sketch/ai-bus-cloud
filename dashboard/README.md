# AI-BUS / Executive Control

**VERIFIED SNAPSHOT · 2026-12-04 18:29 KST** — not live telemetry. Private GitHub authenticated view.

[Command Center](https://docs.google.com/document/d/1ImJgL34LzL1FqM4KviOM6i6GzIeoxQerT73jj2Q1iEA/edit) · [Execution history](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions) · [Dashboard HTML source](index.html) · [Download latest HTML artifact from Actions](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions)

| Metric | Actual |
|---|---|
| Recorded work items | 12 |
| Completed with evidence | 4 |
| Cloud metadata authenticated | 3 / 4 registered |
| One-time OpenRouter review | HTTP 200, no usable output, reported $0 |
| Mac live heartbeat | Unknown |

## Work & outputs

| Project / ID | Work | Status | Evidence |
|---|---|---|---|
| CAREER / CAR-01 | Application tracker deduplication | DONE | [119 tracker rows checked in prior report; not 119 unique applications.](https://docs.google.com/document/d/1v42QEl5Jc8AiFbu8BIU5TfiNMT9-g-7prL4yB_wtufI/edit) |
| CAREER / CAR-02 | F&F application and interview draft | REVIEW | [Draft exists; official listing status not reverified; no application submitted.](https://docs.google.com/document/d/1v42QEl5Jc8AiFbu8BIU5TfiNMT9-g-7prL4yB_wtufI/edit) |
| CAREER / CAR-03 | P&G assessment preparation | WAITING | [Invitation documented; candidate must complete assessment personally.](https://docs.google.com/document/d/1v42QEl5Jc8AiFbu8BIU5TfiNMT9-g-7prL4yB_wtufI/edit) |
| BUSINESS / BUS-01 | GA4 synthetic sample and UTM QA checker | REVIEW | [Prior report records 8 JS assertion groups; product integration and publishing not verified.](https://docs.google.com/document/d/1v42QEl5Jc8AiFbu8BIU5TfiNMT9-g-7prL4yB_wtufI/edit) |
| BUSINESS / BUS-02 | Contribution Profit Guard | DONE | [Committed; offline tests passed; optional product feature, not published.](https://github.com/dmktkbh95-sketch/ai-bus-cloud/blob/main/contribution_guard.py) |
| EDIT STANDARD / EDIT-01 | ROAS vs growth carousel | REVIEW | [Six-slide copy prepared; design and publication not verified.](https://docs.google.com/document/d/1v42QEl5Jc8AiFbu8BIU5TfiNMT9-g-7prL4yB_wtufI/edit) |
| PERSONAL DEVELOPMENT / DEV-01 | Cloud provider metadata verification | DONE | [Three HTTP 200; Groq 403; no generation calls in metadata check.](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306732988) |
| PERSONAL DEVELOPMENT / DEV-02 | OpenRouter independent review | BLOCKED | [HTTP 200; finish=length; 508 tokens, USD 0; no usable answer; no retry.](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306973942) |
| AI PLAYBOOK / PLAY-01 | Contribution margin & verification gates | DONE | [Deterministic calculation and cloud metadata gate recorded.](https://github.com/dmktkbh95-sketch/ai-bus-cloud/tree/main/playbook) |
| SYSTEM / SYS-01 | Mac heartbeat and Drive round trip | BLOCKED | [No RESULT or heartbeat files observed; existing jobs not duplicated.](https://docs.google.com/document/d/1ImJgL34LzL1FqM4KviOM6i6GzIeoxQerT73jj2Q1iEA/edit) |
| SYSTEM / SYS-02 | Authenticated mobile dashboard | REVIEW | [Responsive private snapshot built; authenticated web serving and phone access not verified.](https://github.com/dmktkbh95-sketch/ai-bus-cloud/tree/main/dashboard) |
| SYSTEM / SYS-03 | Executive scheduling | REVIEW | [Enabled hourly; latest recorded run did not complete tasks.](https://docs.google.com/document/d/1ImJgL34LzL1FqM4KviOM6i6GzIeoxQerT73jj2Q1iEA/edit) |

## AI providers

- **Claude:** Cloud metadata HTTP 200; generation not tested here. [Evidence](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306732988)
- **Gemini:** Cloud metadata HTTP 200; local generation reported by Buddy. [Evidence](https://drive.google.com/open?id=1TKaq3Rxbhe97Of5ma2oi8c1_rUa3YmPh)
- **Groq:** Cloud metadata HTTP 403. [Evidence](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306732988)
- **OpenRouter:** Cloud HTTP 200; one generation exhausted token cap, no review text. Reported USD 0.. [Evidence](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306973942)
- **OpenAI API:** No key configured; ChatGPT scheduling is separate. [Evidence](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47305576065)
- **Codex / Mac:** Historical local validation; no current heartbeat. [Evidence](https://docs.google.com/document/d/1ImJgL34LzL1FqM4KviOM6i6GzIeoxQerT73jj2Q1iEA/edit)

## Verified events

- 09:29:30 UTC — **OpenRouter**: Actual HTTP 200, 508 tokens, $0; empty usable answer, finish length. [Evidence](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306973942)
- 2026-12-04 — **Cloud metadata**: Claude, Gemini, OpenRouter 200; Groq 403. [Evidence](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306732988)
- 2026-12-04 — **Offline CI**: Tests passed for contribution guard and metadata gate. [Evidence](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/47306732998)
- 17:48 KST — **Gemini / Buddy**: Actual synthetic case response reported; subsequent deterministic contribution calculation produced. [Evidence](https://drive.google.com/open?id=1TKaq3Rxbhe97Of5ma2oi8c1_rUa3YmPh)
- 17:06 KST — **ChatGPT scheduler**: Last recorded run incomplete; no successful autonomous output claimed. [Evidence](https://docs.google.com/document/d/1ImJgL34LzL1FqM4KviOM6i6GzIeoxQerT73jj2Q1iEA/edit)

No public web server. Download the HTML artifact and open locally; private web hosting / phone access is not verified. Source snapshot can be refreshed when authenticated hosting is available. No synthetic live progress.

## Discussion room

[AI discussion room](chat.html) · [Verified message archive](discussions.json). Original responses, summaries, truncated outputs and system events are distinguished. No live inference or fabricated messages. Refresh reloads the deployed archive, not a live API.

## V3 unified app

[Open unified authenticated app](https://ai-bus-executive-control.vercel.app). One responsive interface with Home, Work, AI Chat, Outputs and System. Legacy chat.html renders the same app with the chat tab selected. Snapshot refresh every 60 seconds when visible; no real-time worker or automatic deployment claims. No offline caching of personal records.

## Dashboard build check

After editing `template.html`, `snapshot.json` or `discussions.json`, run
`python dashboard/build.py` and commit both generated pages (`index.html` and
`chat.html`). Run `python dashboard/build.py --check` for a read-only check.
Offline CI runs the same check through the unit tests. No credentials are needed.
