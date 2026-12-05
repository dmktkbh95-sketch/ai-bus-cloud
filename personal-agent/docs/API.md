# 하루(HARU) 로컬 API — 계약 문서

- 기준: 2026-12-05, 서버 `server/app.py` (**v0.4.2** — ①스트리밍은 완료 신호(`done: true`·`[DONE]`)를 실제로 받았을 때만 완료, 없이 끝나면 `502 code=stream_ended_before_done`이고 부분 응답을 저장하지 않는다 ②워커의 실패 경로도 취소를 본다 — 취소가 먼저 접수됐으면 `cancelled`/`timed_out_after_cancel`로 마감 ③로컬 모델 오류에 `local_model_unreachable`·`model_not_installed` 코드. v0.2.0의 승인 만료 fail-closed·`expectedActionHash`·증거 메타·local-only 정책은 그대로)
- 전송: JSON(UTF-8). 모든 응답은 `Cache-Control: no-store`.
- 서버 DB가 유일한 원본이고, 클라이언트(localStorage)는 캐시다.
- 이 문서에 없는 경로는 404 `{"error": "없는 API 경로입니다."}`.

## 1. 인증

| 상황 | 규칙 |
|---|---|
| `HARU_HOST`가 `127.0.0.1`(기본) | 토큰 없이 동작. `HARU_TOKEN`을 넣으면 아래 규칙이 적용된다. |
| `HARU_HOST`가 `0.0.0.0` 등 외부 인터페이스 | `HARU_TOKEN`이 **필수**. 없으면 기동을 거부하고 종료코드 2로 끝난다(경고 출력). |

토큰이 설정돼 있으면 **모든 `/api/*`·`/v1/*` 요청**에 다음 중 하나가 필요하다.

```
Authorization: Bearer <token>
X-Haru-Token: <token>
```

- 없거나 틀리면 `401` + `{"error": "인증이 필요해요. ..."}` (한국어), `WWW-Authenticate: Bearer realm="haru"`.
  `/v1/*`는 같은 401을 OpenAI 모양(`{"error": {"type": "authentication_error", ...}}`)으로 낸다.
- 정적 파일(`/`, `/js/*` 등)은 토큰 없이 제공한다(앱 껍데기).
- `OPTIONS`(프리플라이트)는 토큰 없이 204로 응답한다(브라우저가 Authorization을 못 붙이기 때문).
- 토큰은 로그에 남기지 않는다.

## 2. CORS

- 전체 허용(`*`) 없음. 다음만 허용한다.
  - `HARU_ORIGINS`(쉼표 구분, 끝 슬래시 무시)
  - 기본값 `capacitor://localhost`, `http://localhost` (Capacitor 앱 WebView)
  - 요청 자신의 출처(동일 출처: Origin의 host가 요청 Host와 같을 때)
- 허용된 오리진에만 `Access-Control-Allow-Origin: <그 오리진>`, `Vary: Origin`,
  `Access-Control-Allow-Headers: authorization, content-type, accept, x-haru-token, x-haru-conversation`과
  `Access-Control-Expose-Headers: X-Haru-Conversation`을 붙인다(브라우저가 `/v1` 응답의 방 id 헤더를 읽을 수 있게).
- 목록 밖 오리진에는 CORS 헤더를 **붙이지 않는다.** 그 오리진의 `/api/*`·`/v1/*` 프리플라이트는 `403`.
- `/v1/*`도 같은 규칙이고 `OPTIONS`에 204로 응답한다(Open WebUI를 `:3000`에서 띄우면 `HARU_ORIGINS=http://localhost:3000`).

## 3. 엔드포인트

### `GET /api/health`

```json
{
  "ok": true, "app": "haru", "version": "0.4.2",
  "time": "2026-12-05T08:02:35+00:00",
  "providers": {
    "gemini": false, "groq": false, "openrouter": false,
    "ollama": {"reachable": false, "models": []},
    "openai_compatible": {"enabled": false, "url": "http://127.0.0.1:8766",
                          "model": "haru-tiny-ab-v02", "autoEligible": false}
  },
  "policy": {"externalAllowed": false, "researchEnabled": false,
             "tokenRequired": false, "origins": ["capacitor://localhost", "http://localhost"],
             "localEndpointOk": true, "localEndpointIssues": []},
  "worker": {"enabled": true, "running": true, "pollInterval": 1.0, "timeout": 120.0,
             "slotWait": 300.0, "callsInFlight": 0, "slotsHeld": 0, "jobsWaitingSlot": 0,
             "maxConcurrentCalls": 1},
  "db": {"ok": true, "messages": 0, "memories": 0, "jobs": 0, "orphanRunning": 0, "path": ".../app.db"}
}
```

- `worker.enabled`는 `HARU_WORKER=1`로 설정됐는지, `running`은 이 서버 프로세스에서 워커 스레드가 살아 있는지다. 둘이 다르면(켰는데 스레드가 없거나 그 반대) 뭔가 잘못된 것이다.
- `policy.localEndpointOk`는 로컬 provider 주소(`OLLAMA_HOST`·`HARU_RESEARCH_URL`)가 loopback·허용 목록 안인지다(v0.3.0). `false`면 `localEndpointIssues`에 어느 설정이 문제인지 읽을 수 있게 적는다.
  - health가 로컬 모델에 보내는 상태 확인 GET(`/api/tags`)은 **로컬(loopback·허용 목록) 주소에만** 나간다(v0.4.1). 주소가 허용 범위 밖이면 요청을 만들지 않고 unreachable로 보고한다(프록시를 거쳐 밖으로 나가는 GET 없음).
- `worker.callsInFlight`·`worker.slotsHeld`·`worker.jobsWaitingSlot`은 v0.4.0 관측값이다. `callsInFlight`는 **지금 실제로 돌고 있는 모델 호출 스레드 수**, `slotsHeld`는 잡혀 있는 동시 호출 슬롯 수(최대 `maxConcurrentCalls`), `jobsWaitingSlot`은 슬롯이 비기를 기다리는 작업 수다. 타임아웃으로 실패 처리된 작업이 있는데 `callsInFlight`가 1이면 **그 모델 호출은 아직 진행 중**이라는 뜻이다(자동 재실행 금지). `jobsWaitingSlot`이 계속 0이 아니면 앞선 호출이 끝나지 않은 것이다(슬롯 대기 상한 `slotWait`을 넘기면 `slot_timeout`으로 실패).
- `db.orphanRunning`은 **승인을 소비하지 않은 채 `running`으로 남은 작업 수**다(v0.3.0 진단). 정상이면 0이고, 0보다 크면 승인 없이 실행 중이 된 비정상 행이 있다는 뜻이다(워커가 집기 전에 `failed` + `orphan_running_no_approval`로 정리한다. **옛 행 구제는 기본 꺼짐** — 아래 "옛 running 행 구제" 참고).

DB를 읽지 못하면 `500` + `{"error": "..."}` (성공으로 넘기지 않는다).

### 기억

| 메서드·경로 | 설명 |
|---|---|
| `GET /api/memories?limit=50&consent=1` | 기억 목록(최신순). `consent=1`이면 승인된 것만. |
| `POST /api/memories` | `{"text": "...", "source": "user"\|"model"}` |
| `DELETE /api/memories/{id}` | 삭제. 없으면 404. |
| `GET·POST /api/memory` | 예전 클라이언트용 하위호환 별칭(같은 동작). |

- `POST` 응답: `{"ok": true, "memory": {"id": 1, "body": "...", "scope": "user", "source": "user", "consent": 1, "created_at": "...", "updated_at": "..."}}`
- `text`는 300자에서 잘린다. 공백 정리 후 빈 값이면 400.
- **승인 규칙**: `source: "user"`는 `consent: 1`(바로 주입), `source: "model"`은 `consent: 0`(저장만, 주입 안 함).
  요청에 `"consent": true`를 명시하면 모델 제안 기억도 승인 상태로 저장된다.
- 프롬프트에는 `consent = 1`인 기억만 들어간다. 건수 20건·각 300자 상한.

### 대화

#### `POST /api/chat`

요청:

```json
{
  "message": "안녕",
  "conversationId": "(선택)",
  "history": [{"role": "user", "content": "..."}],
  "memory": ["사용자가 방금 넣은 기억"],
  "provider": "", "model": ""
}
```

- `message` 필수(최대 4000자).
- `conversationId`를 안 보내면 서버가 `conv_<16hex>`를 만들어 응답에 돌려준다.
- `history`를 안 보내면 서버가 그 `conversationId`의 최근 메시지 20건을 DB에서 읽어 쓴다.
  **한계(v0.4.2)**: 4,000자·20건은 글자·개수 상한일 뿐 **토큰 상한이 아니다**. 모델별 컨텍스트 창을
  계산하지 않으므로 긴 이력은 제공자가 거절할 수 있고, 그 오류는 그대로 전달된다(`502` + 제공자 사유). 근거: docs/DECISIONS.md 40.
- `memory`는 사용자가 직접 넣은 기억으로 보고 승인된 것으로 취급한다.
- `provider`: `""`(자동=로컬), `ollama`, `gemini`, `groq`, `openrouter`, `openai_compatible`(연구용).

응답 `200`:

```json
{
  "ok": true,
  "conversationId": "conv_3f9c...",
  "conversationIdGenerated": true,
  "reply": "...",
  "provider": "ollama",
  "model": "qwen2.5:7b-instruct",
  "usage": {"input": 5, "output": 3},
  "memoryUsed": 2,
  "persona": {"id": "default", "version": 1}
}
```

- `provider`/`model`은 **실제로 호출한 제공자**다(화면의 "지금 두뇌" 표시용).
- 대화 저장이 실패하면 `500`(응답만 보내고 저장을 삼키지 않는다).

`context` 조립은 `server/context.py`의 `build_context()` 한 곳에서만 한다:
`persona + 최근 대화 + 승인된 기억`. 제공자별 요청 본문은 `providers.build_payload()`가
그 context를 옮기기만 하므로, 모델을 바꿔도 대화 내용·프롬프트는 같다.

#### `GET /api/conversations/{id}/messages?limit=200`

```json
{
  "ok": true, "conversationId": "conv-iso-a", "exists": true,
  "conversation": {"id": "conv-iso-a", "title": "A 대화", "created_at": "...", "updated_at": "..."},
  "messages": [
    {"id": 12, "role": "user", "content": "A 대화", "provider": null, "model": null, "created_at": "..."},
    {"id": 13, "role": "assistant", "content": "...", "provider": "ollama", "model": "qwen2.5:7b-instruct", "created_at": "..."}
  ]
}
```

- 그 `conversationId`의 메시지만 돌려준다(다른 대화와 섞이지 않는다).
- 아직 없는 대화는 `200` + `exists: false`, `messages: []`.

### 작업 큐(jobs)

| 메서드·경로 | 설명 |
|---|---|
| `GET /api/jobs?state=&conversationId=&limit=50` | 목록(최신순). 비어 있으면 빈 배열. 서버가 더미를 만들지 않는다. 각 작업에 `actionHash`·`summary`·`errorCode`가 실린다. |
| `POST /api/jobs` | 생성(아래 본문). 상태는 `pending_approval`. |
| `GET /api/jobs/{id}` | 단건. 없으면 404. |
| `POST /api/jobs/{id}/approve` | **사용자 승인**. body `{"expectedActionHash": "<64-hex>"}` 필수. 승인 화면이 본 해시와 현재 내용의 해시가 다르면 409(내용이 바뀌었으니 새로 승인). `pending_approval`일 때만. `approvalToken`을 응답에 1회 발급하고 `approved_at`·`approved_hash`·`approval_expires_at`(기본 30분)을 기록. `running`/`done`/`failed`면 409. 같은 순간에 두 번 들어온 승인은 한 번만 기록된다(409 `approval_race`). |
| `POST /api/jobs/{id}/run` | **실행 시작**. body `{"approvalToken": "..."}` 필수, `expectedActionHash`(선택 — 앱이 본 해시)로 **3자 판정**을 한다: (i) 승인 뒤 서버 내용이 바뀌었으면(`approved_hash` ≠ 현재 해시) 409 `payload_changed` + **승인 무효화**(토큰·approved_at·approved_hash·만료 시각 NULL, state는 `pending_approval`, 사유는 `invalidated_reason`), (ii) 서버 내용은 승인한 그대로이고 앱 해시만 다르면 409 `action_mismatch` + **토큰 보존** + 응답에 현재 `actionHash`, (iii) 셋이 같으면 200 `running`. 검사 순서는 **토큰 → 형식(400 `invalid_action_hash`) → 만료 → 상태 → 3자 판정**이고, (iii)의 읽기·판정·승인 소비·state 전이가 **한 트랜잭션**(`BEGIN IMMEDIATE`, `attempt` +1)이다. (i)의 무효화는 **별도 트랜잭션으로 커밋한 뒤** 409를 낸다(v0.4.0 — 응답 직렬화·전송이 실패해도 무효화는 남는다). 토큰 없음·불일치 403(만료됐어도 아무것도 지우지 않는다), 미승인(또는 이미 실행/종료) 409, 이미 무효화된 승인이면 409 `approval_invalidated`(+`reason`), 토큰이 맞는데 승인 유효 시간이 지났거나 읽을 수 없으면 409 `approval_expired`(토큰·만료 시각을 지우고 `pending_approval` 유지 — fail-closed). 성공 시 `pending_approval → running` + `approval_consumed_at`·`attempt` 기록. 그 뒤 처리는 워커가 맡는다(아래 "작업 실행 워커"). |
| `POST /api/jobs/{id}/cancel` | **사용자 취소**(A-10 실행 전 · A-11 실행 중). body 없음(또는 `{}`). `pending_approval`이면 지금처럼 즉시 `failed` + `error` `사용자가 실행 전에 취소했어요.` + `finished_at` + `approval_token`·`approval_expires_at` NULL. `running`이면 **200으로 접수**하고 `state`는 `running` 그대로, `cancel_requested_at`만 기록한다(워커가 집어 정리 — 아래 "실행 중 취소"). `done`/`failed`는 409, 없는 작업은 404. 두 경우 모두 응답에 `cancelRequestedAt`이 실린다. |
| `POST /api/jobs/{id}/state` | 내부 진행 보고용 `{"state": "done", "error": "..."}`. **`pending_approval → running`은 막혀 있다(409)** — 실행은 `/run`으로만. |

#### actionHash — 승인한 내용과 실행할 내용의 결속

작업 내용 중 **실행에 영향을 주는 필드만** 정규화해 SHA-256을 취한 64자 소문자 hex다.

```
payload   = {"id": <int>, "requestId": <str|"">, "conversationId": <str|"">, "title": <str|"">, "message": <str|"">,
             "payload": <dict|list|{}>}
canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
actionHash = sha256(canonical.encode("utf-8")).hexdigest()
```

- `message`는 실제 실행될 메시지(payload.message, 없으면 빈 문자열)다. `title`은 저장된 제목,
  `requestId`·`conversationId`는 없으면 빈 문자열이다.
- `payload`는 작업 payload의 **값 전체**다(객체가 아닌 비정형 행은 `{}`). 워커가 실행할 때
  `payload.provider`·`payload.model`을 실제로 읽으므로, 이 값이 해시 밖에 있으면 승인 뒤 provider만
  바꾼 작업이 해시 대조를 통과해 승인 화면에서 본 것과 다른 제공자로 실행될 수 있다(v0.1.7에서 닫았다).
- **v0.1.6에서 승인해 둔 `pending_approval` 행은 옛 해시라 `/run`이 409 `action_mismatch`다.** 다시 조회해 새 `actionHash`로 `/approve`를 받아야 한다(클라이언트가 해시를 계산할 필요는 없다 — 서버가 준 `actionHash`를 저장·재전송하면 된다).
- `state`·`updatedAt`·`startedAt`·`finishedAt`·`error`·`result`처럼 실행 뒤에 바뀌는 값은 **해시에 넣지 않는다**
  (승인 전후로 해시가 흔들리면 정상 작업도 실행할 수 없게 된다).
- 작업 객체(단건·목록·생성·승인 응답)에 항상 `actionHash`로 실린다. 토큰은 여전히 응답에 넣지 않는다(발급 때 1회만).
- `summary`는 승인 화면이 보여 주는 실행 본문(실행될 메시지)이다. 닷 v0.2 클라이언트가 `summary`와 `actionHash`를
  모두 요구하므로 서버가 함께 내려준다.

승인 흐름 (요약):

```
모델은 job을 pending_approval로 만들 수만 있다
  →  사용자가 승인 화면에서 본 actionHash를 /approve에 보내고
  →  서버가 현재 해시와 대조해 같으면 approvalToken 발급(+approved_hash·approval_expires_at 저장)
  →  /run이 토큰·만료 시각·세 해시(client·approved·current)를 다시 대조하고 pending_approval → running
  →  워커가 처리
```

#### 3자 해시 판정 (`/run`) — v0.3.0

v0.2.0은 승인 뒤 내용이 바뀐 경우도 `action_mismatch`로 답하면서 **토큰을 남겼다**. 그래서 "재승인하세요"라는
응답을 받고도 원래 토큰으로 다시 `/run`하면 승인 화면과 다른 내용이 그대로 실행되는 모순이 있었다(닷 지적).
v0.3.0은 해시를 세 개로 나눠 판정한다.

| 세 해시 | 어디서 |
|---|---|
| `client_hash` | 요청 body `expectedActionHash`(앱이 본 해시). 없으면 `null` |
| `approved_hash` | `/approve` 때 저장한 해시(사용자가 승인한 내용) |
| `current_hash` | 지금 서버의 payload로 계산한 해시 |

| 경우 | 판정 | 응답 | 승인·토큰 |
|---|---|---|---|
| (i) `approved_hash` ≠ `current_hash` | 승인 뒤 **서버 쪽 내용이 바뀌었다.** 이 승인으로는 절대 실행하지 않는다 | `409` `code=payload_changed`, 문구 `승인한 내용이 바뀌어 새로 승인해야 합니다. …`, `actionHash`(현재 값) | **승인 무효화** — `approval_token`·`approved_at`·`approved_hash`·`approval_expires_at` NULL, state는 `pending_approval` 유지 |
| (ii) `approved_hash` = `current_hash`, `client_hash`만 다름 | 앱이 낡은 화면을 들고 있다. 서버 내용은 승인한 그대로다 | `409` `code=action_mismatch`, 문구 `앱이 본 actionHash와 지금 작업 내용이 달라요. … 새로 승인해 주세요.`, **현재 `actionHash`를 응답에 실어** 화면이 스스로 갱신할 수 있게 한다 | **토큰 보존** — 같은 토큰 + 맞는 해시로 다시 `/run`하면 실행된다 |
| (iii) 셋이 모두 같음 | 승인한 그대로 실행 | `200`, `state=running`, `actionHash` | 토큰 소비(1회용) + `approval_consumed_at` 기록 |

- (i)이 (ii)보다 먼저다. 서버 내용이 바뀌었으면 앱 해시도 틀렸어도 `payload_changed`다(승인 자체가 무효인 쪽이 근본).
- `approved_hash`가 비어 있는 옛 승인(승인만 하고 해시를 남기지 않던 버전)도 (i)로 처리한다 — 승인한 내용과 지금 내용이 같다는 것을 증명할 수 없기 때문이다. 다시 승인하면 실행된다.
- **한 트랜잭션**: `/run`의 (iii) 정상 경로는 `BEGIN IMMEDIATE`로 쓰기 잠금을 잡고 SELECT·판정·승인 소비·UPDATE를 같은 트랜잭션에서 끝낸다. 그래서 해시를 대조한 시점과 UPDATE 사이에 다른 연결이 payload를 바꿀 수 있는 창이 없다(다른 연결의 쓰기는 트랜잭션이 끝날 때까지 기다린다).
- (i)의 무효화는 **자기 트랜잭션**이다(v0.4.0): 관정 트랜잭션을 끝낸 뒤 `BEGIN IMMEDIATE`·무효화 UPDATE·`COMMIT`을 먼저 끝내고 그 다음 409를 만든다. 같은 트랜잭션 안에서 지우면 응답을 만들다(직렬화·전송) 예외가 날 때 롤백되어 **무효가 되어야 할 토큰이 살아남는다**.
- 무효화 UPDATE는 **CAS**다: `WHERE id=? AND COALESCE(approved_hash,'')=? AND state='pending_approval'`. 그사이 누군가 다시 승인·실행했으면 0행으로 끝나 새 승인을 건드리지 않고, 최신 행으로 다시 판정해 응답한다(여전히 내용이 다르면 다시 CAS, 새 내용으로 승인되어 있으면 `action_mismatch`).
- 무효화 **사유**: `invalidated_reason`(`payload_changed`)·`invalidated_at`을 남기고, 작업 객체에 `invalidatedReason`·`invalidatedAt`으로 실린다. 무효화는 응답보다 먼저 확정되므로 그 409를 받지 못한 클라이언트가 이후 `/run`하면 **409 `approval_invalidated`**(`reason` 포함)로 원인을 알 수 있다. 그래서 409 전달 자체는 best-effort다(강한 보장이 아니다 — docs/DECISIONS.md 20).
- **실행 회차(`attempt`)**: `/run`이 running으로 올릴 때 +1. 워커의 실행 기록(evidence) 갱신은 `attempt`를 조건으로 걸어 타임아웃으로 포기한 이전 회차가 늦게 깨어나도 새 회차 행을 덮어쓰지 않는다(작업 객체에 `attempt`로 실린다).

- `approval_token`은 `/approve`에서만 발급되는 32자 내외 랜덤이고, 응답 `approvalToken`으로 한 번만 나간다.
  작업 객체(`job`)와 목록에는 싣지 않는다. 다시 `/approve`하면 새 토큰이 발급되어 이전 토큰은 무효가 된다.
- 토큰은 **1회용**이다. `/run`이 성공하면 `approval_token`과 `approval_expires_at`을 즉시 지운다(NULL). 다시 실행하려면 다시 approve 받아야 한다. `approved_at`은 승인 기록으로 남긴다.
- 승인 시점의 해시를 `jobs.approved_hash`에 저장하고 `/run`에서 현재 해시와 다시 대조한다. 승인 → 실행 사이에
  제목·메시지·requestId·conversationId가 바뀌면 실행은 409로 거부된다.
- 모델 출력(대화 응답)은 이 두 엔드포인트를 부를 수 없다. `/api/chat`은 대화 저장만 하고 job 상태를 건드리지 않는다.
  모델 응답에 실행 명령이 들어 있어도 job은 `pending_approval` 그대로다(테스트로 고정).
- 토큰 비교는 `hmac.compare_digest`(타이밍 안전 비교).

#### 승인 만료(TTL)

승인은 영원히 유효하지 않다. 승인 시 `approval_expires_at`(UTC ISO, 기본 **30분** 뒤)을 저장하고, 그 시각이 지난 뒤의 `/run`은 실행하지 않는다.

| 항목 | 규칙 |
|---|---|
| 유효 시간 | `HARU_APPROVAL_TTL_SEC`(초, 기본 `1800`). 0 이하·해석할 수 없는 값은 1800으로 되돌린다. |
| 만료 뒤 `/run` | `409` + `{"error": "승인 유효 시간(30분)이 지났어요. 아직 실행되지 않았으니 결과가 반영된 것은 없습니다. 다시 승인해 주세요.", "code": "approval_expired"}` |
| 만료 뒤 정리 | `approval_token` · `approval_expires_at`을 NULL로 지운다. `approved_at`(승인 이력)은 남긴다 |
| state | **`pending_approval` 그대로** — 새 state를 만들지 않는다(클라이언트가 아는 상태 이름은 그대로) |
| 승인 소비 표시 | `/run`이 running으로 올릴 때 `approval_consumed_at`(승인을 실제로 소비한 시각)을 남긴다(v0.3.0). 정상 running 행은 이 값이 있고, `running`인데 NULL이면 승인 없이 running이 된 비정상 행이다(워커가 `failed` + `orphan_running_no_approval`로 정리). `approval_expires_at`의 NULL만으로는 정상·비정상을 가릴 수 없어서 따로 둔다 |
| 다시 실행 | 다시 `/approve`하면 새 토큰과 새 만료 시각이 발급된다 |
| 노출 | 작업 객체에 `approvalExpiresAt`(문자열 ISO, 없으면 `null`). 토큰은 어디에도 싣지 않는다 |
| 읽을 수 없는 만료 시각 | `approval_expires_at`이 NULL·빈 문자열·해석 불가면 **만료로 본다(fail-closed)** — 실행하지 않고 같은 409 `approval_expired`로 거부하며 문구는 `승인 유효 시간을 확인할 수 없어 실행하지 않았어요(저장된 승인 시각이 없거나 손상됐어요). … 다시 승인해 주세요.` |
| 예전 승인 | `approval_expires_at`이 NULL인 행을 `/run`하면 위 fail-closed 규칙으로 409다(신선함을 증명할 수 없으므로 실행하지 않는다). 다시 `/approve`하면 실행된다 — 승인 이력은 남아 있으므로 화면은 그대로 다시 승인받으면 된다 |

- **왜 fail-closed인가**: 승인 게이트가 묻는 것은 "이 승인이 아직 유효함을 증명할 수 있는가"다. 만료 시각을 읽을 수 없으면 증명할 수 없고, 증명할 수 없는 승인으로 모델을 부르면 승인 화면이 본 내용과 다른 실행이 열릴 수 있다. 모델을 부르지 않는 쪽(거절)이 안전하다.
- 승인 기록 자체가 없는 작업(`approved_at`·토큰 NULL)은 만료 검사까지 가지 않고 미승인 409로 끝난다.
- `running` 행의 안전망(워커가 집은 작업의 `approval_expires_at` 확인)은 다르다 — `/run`이 running으로 올릴 때 만료 시각을 지우므로 정상 running 행은 NULL이고, 그 NULL을 만료로 보면 승인을 마친 모든 작업이 실행되지 않는다. 그래서 워커는 **값이 있을 때만** 판정한다.

- 메시지의 `(30분)`은 실제 승인 유효 시간을 사람이 읽는 값으로 쓴 것이다(`HARU_APPROVAL_TTL_SEC=1`이면 `1초`, 900이면 `15분`).
- 이미 만료된 승인에 **틀린 토큰이나 토큰 없는 요청**을 보내면 403이고, 그 요청은 승인을 지우지 않는다(검사 순서가 토큰 → 만료이기 때문이다). 만료 정리(토큰·만료 시각 NULL)는 **토큰이 맞는** 요청이 만료를 만났을 때만 일어난다.
- 작업 목록·단건은 만료된 승인도 `state: "pending_approval"`, `approved: true`, `approvalExpiresAt: null`로 보여 준다. 화면은 `state`가 `pending_approval`이면 다시 승인할 수 있다고 보여 주면 된다.

#### 동시 승인(원자성) — A-12

`/approve`는 한 문장의 조건부 UPDATE(`WHERE id=? AND state='pending_approval' AND approval_token IS <읽은 값>`)로만 승인을 기록한다. 두 기기·두 탭이 같은 작업을 동시에 승인해도 **승인 레코드는 하나만** 남는다.

- 두 번째 요청은 `409` + `{"error": "같은 승인이 방금 처리됐어요. 새로 조회한 뒤 다시 확인해 주세요.", "code": "approval_race"}` (이미 있는 승인은 건드리지 않는다).
- 이미 승인된 뒤 사용자가 다시 승인하는 것은 정상 동작이다 — 새 토큰을 발급하고 이전 토큰을 무효로 만든다. 다만 **이 요청이 시작된 뒤에 만들어진 승인**은 "동시에 들어온 같은 승인"으로 보고 409로 거부한다(요청 도착 시각과 승인 시각을 밀리초로 비교).
- 그래서 어느 쪽이 이겼든 살아 있는 토큰은 하나이고, `/run`은 그 토큰으로만 열린다. 두 요청이 같은 밀리초에 걸려 시간으로 갈라지지 않으면 재승인으로 처리되어 마지막 토큰만 유효하다(결과는 같다 — 승인은 하나, 실행은 한 번).

#### 에러 코드(승인 게이트)

| 상황 | 상태 | `code` | `error`(한국어) |
|---|---|---|---|
| 없는 작업 | 404 | — | `그 작업을 찾지 못했어요: {id}` |
| `/approve`에 expectedActionHash 없음 | 400 | — | `expectedActionHash가 필요해요. 승인 화면에서 본 작업의 actionHash를 body에 담아 주세요.` |
| `/approve`의 해시가 현재 내용과 다름 | 409 | `action_mismatch` | `작업 내용이 바뀌었어요. 새로 승인해 주세요.` |
| 같은 승인이 동시에 두 번 | 409 | `approval_race` | `같은 승인이 방금 처리됐어요. 새로 조회한 뒤 다시 확인해 주세요.` 또는 `다른 승인이 먼저 처리됐어요. 작업을 다시 조회한 뒤 승인해 주세요.` |
| 승인 유효 시간이 지난 뒤 run | 409 | `approval_expired` | `승인 유효 시간(30분)이 지났어요. 아직 실행되지 않았으니 결과가 반영된 것은 없습니다. 다시 승인해 주세요.` |
| 미승인 상태에서 run | 409 | — | `아직 승인되지 않은 작업이에요. 앱에서 먼저 승인(POST /api/jobs/{id}/approve)해야 실행할 수 있어요.` |
| 토큰 없음 | 403 | — | `승인 토큰이 필요해요. 승인할 때 받은 approvalToken을 body에 담아 주세요.` |
| 토큰 불일치(만료된 승인이어도) | 403 | — | `승인 토큰이 올바르지 않아요.` — 이때는 승인을 지우지 않는다 |
| `/run`의 `expectedActionHash`가 현재 actionHash와 다름 (서버 내용은 승인한 그대로) | 409 | `action_mismatch` | `앱이 본 actionHash와 지금 작업 내용이 달라요. … 새로 승인해 주세요.` — **토큰을 지우지 않는다**(응답의 `actionHash`로 화면을 갱신하고 같은 토큰으로 다시 실행할 수 있다) |
| `/run`의 `expectedActionHash` 형식 오류(64자 hex 아님·문자열 아님) | 400 | `invalid_action_hash` | `expectedActionHash는 64자 hex여야 해요(작업의 actionHash를 그대로 담아 주세요).` |
| 승인 뒤 **서버 쪽** 내용이 바뀐 채 run (v0.3.0 (i)) | 409 | `payload_changed` | `승인한 내용이 바뀌어 새로 승인해야 합니다. …` — 승인 무효화(토큰·approved_at·approved_hash·만료 NULL), state는 `pending_approval` |
| 무효화 CAS가 재시도 3회 안에도 계속 0행(승인·내용이 계속 바뀜, v0.4.1) | 409 | `approval_race` | `승인 상태가 계속 바뀌고 있어요. 잠시 뒤 다시 확인해 주세요.` — **무효화를 단정하지 않고 토큰도 건드리지 않는다**(무효화가 실제로 일어나지 않았는데 `payload_changed`라고 말하지 않는다) |
| 이미 실행된 작업에 같은 토큰으로 다시 run (A-3) | 409 | — | `/run`이 성공하면 토큰을 지우므로 `아직 승인되지 않은 작업이에요. …` |
| 이미 running/done/failed에서 run·approve | 409 | — | `이미 {state} 상태라 실행/승인할 수 없어요.` |
| 실행 중/끝난 작업 취소 | 409 | — | `이미 {state} 상태라 취소할 수 없어요. 끝난 작업은 취소할 수 없어요.` (`running`은 이제 200 접수이므로 이 문구는 `done`/`failed`에만 해당한다) |
| `state` 엔드포인트로 `pending_approval → running` | 409 | — | `pending_approval에서 running으로는 상태 API로 바꿀 수 없어요. … /run에 approvalToken을 담아 실행해 주세요.` |
| `approvalToken`이 문자열이 아님 | 400 | — | `approvalToken은 문자열이어야 해요.` |

- 오류 본문은 `{"error": "<한국어 문장>"}`이고, 위에 `code`가 적힌 경우에만 `code`가 함께 온다(모르는 클라이언트는 `error`만 읽으면 된다).
- `approvalToken`·`expectedActionHash`에 **비ASCII 문자**가 와도 응답은 끊기지 않는다(2026-12-05 수정). 토큰은 403 `승인 토큰이 올바르지 않아요.`, 해시는 409 `action_mismatch`로 끝나고 게이트 상태(토큰 보존·미실행·attempt 0)는 그대로다. 비교는 ASCII/비ASCII를 같은 경로(UTF-8 bytes 상수 시간 비교)로 처리하므로 ASCII 입력의 결과는 예전과 같다. (`/run`의 `expectedActionHash`는 형식 검사가 먼저라 비ASCII면 지금처럼 400 `invalid_action_hash`.)

`/approve` 요청·응답:

```json
// 요청
{"expectedActionHash": "3f9c...64자"}
// 응답 200
{
  "ok": true,
  "actionHash": "3f9c...64자",
  "job": { "id": 1, "state": "pending_approval", "actionHash": "3f9c...64자", "summary": "아침 브리핑 정리",
           "approved": true, "approvedAt": "2026-12-05T09:12:03.421+00:00", "...": "..." },
  "approvalToken": "9f3c...32자",
  "approvedAt": "2026-12-05T09:12:03.421+00:00",
  "approvalExpiresAt": "2026-12-05T09:42:03.421+00:00",
  "id": 1, "state": "pending_approval"
}
```

`/run` 요청·응답:

```json
// 요청 — approvalToken은 필수, expectedActionHash는 선택(있으면 대조)
{"approvalToken": "9f3c...32자", "expectedActionHash": "3f9c...64자"}
// 응답 200
{"ok": true, "job": {"id": 1, "state": "running", "...": "..."}, "id": 1, "state": "running"}
```

- `expectedActionHash`를 보내면 서버가 **지금** 계산한 actionHash와 `hmac.compare_digest`로 대조한다. 앱이 승인 화면에서 본 내용 그대로 실행되는지를 앱 쪽에서도 확인하는 계약이다.
- 다르면 409 `action_mismatch`이고 **승인 토큰을 지우지 않는다**. 앱이 작업을 다시 읽어 새 해시로 다시 승인하면 보존된 토큰 대신 새 토큰으로 실행한다(서버가 앱의 승인을 대신 버리지 않는다).
- 보내지 않으면 예전 동작 그대로다(서버의 `approved_hash` 대조만). 하위 호환이 유지된다.
- 형식 검사(400 `invalid_action_hash`)는 **토큰 확인 뒤**에 한다 — 토큰을 모르는 호출자에게 작업 내용에 대한 힌트를 주지 않기 위해서다.

`POST /api/jobs` 본문(1안, 클라이언트 정본):

```json
{"requestId": "req-1", "conversationId": "conv-1", "message": "아침 브리핑 정리"}
```

- `requestId`가 같으면 **새로 만들지 않고** 기존 작업을 돌려준다(멱등). 첫 생성 `201` + `created: true`, 재전송 `200` + `created: false`.
  단, 이번 요청의 내용(`title`·`message`·`payload`·`conversationId`)이 기존 작업과 **같을 때만**이다.
- `requestId`는 같은데 내용이 다르면 `409` + `{"error": "같은 requestId로 이미 다른 내용의 작업이 있어요. 새 작업이면 requestId를 새로 만들어 주세요.", "code": "request_conflict"}`이고
  기존 작업은 바꾸지 않는다. 새 작업이면 `requestId`를 새로 만들면 된다(재전송은 같은 body를 그대로 다시 보낸다).
- `title`만 보내는 예전 형식도 받는다(`{"title": "..."}`). `message`와 `title`이 모두 없으면 400.
- 응답은 `{"ok": true, "created": true, "job": {...}, "id": 1, "state": "pending_approval"}` — 화면이 바로 쓰도록 `id`·`state`를 위에도 둔다.

작업 객체:

```json
{
  "id": 1, "requestId": "req-1", "conversationId": "conv-1",
  "title": "아침 브리핑 정리", "state": "pending_approval",
  "summary": "아침 브리핑 정리",
  "actionHash": "3f9c8a...64자",
  "payload": {"message": "아침 브리핑 정리", "requestId": "req-1", "conversationId": "conv-1"},
  "error": null,
  "errorCode": null,
  "result": null,
  "startedAt": null,
  "finishedAt": null,
  "cancelRequestedAt": null,
  "approved": false, "approvedAt": null, "approvalExpiresAt": null,
  "created_at": "2026-12-05T08:02:35.120+00:00",
  "updated_at": "2026-12-05T08:02:35.120+00:00"
}
```

- `summary`는 승인 화면에 보여 줄 실행 본문이다(payload.message, 없으면 title).
- `actionHash`는 위 정의대로 계산한 64자 hex다. 목록·단건·생성·승인 응답 모두에 실린다.
- `approved`는 사용자가 실행을 연 적이 있는지(`approved_at`이 있는지)다.
- `approvalExpiresAt`은 그 승인이 유효한 마지막 시각(UTC ISO)이다. 승인 전이거나, 만료되어 승인을 지운 뒤에는 `null`이다.
- `result`는 워커가 저장한 **모델 응답 본문**이다. `pending_approval`/`running`이거나 실패한 작업은 `null`.
- `evidence`(모델 호출 메타데이터)는 작업 객체에 **들어 있지 않다** — 내부 관측용이고 API 응답 계약이 아니다(아래 "실행 증거").
- `errorCode`는 실패 사유의 기계용 이름이다(성공·진행 중이면 `null`). 문구를 해석하지 않고 "다시 실행해도 되는가"를
  판단하는 데 쓴다 — 아래 "실패 코드(`errorCode`)" 표.
- `startedAt`은 워커가 처리를 시작한 시각(클레임 시각), `finishedAt`은 `done`/`failed`로 끝난 시각이다. 워커가 집기 전에는 둘 다 `null`.
- `cancelRequestedAt`은 사용자가 취소를 요청한 시각(UTC ISO)이다. 없으면 `null`. `running` + 값이 있으면 "취소 접수, 워커가 정리 중"이고, 워커가 정리하면 `failed`가 된다(아래 "실행 중 취소").
- `approvalToken`은 작업 객체에 절대 포함되지 않는다(승인 응답에서 한 번만). `approved_hash`도 내보내지 않는다.

상태 전이(그 외는 `409`):

```
pending_approval ──▶ running ──▶ done
       │  (승인 토큰 필요:   │
       │   /approve → /run)  │
       └───────────▶└──────▶ failed
```

- `pending_approval → running`은 `POST /api/jobs/{id}/run` + `approvalToken`으로만 된다. `POST /api/jobs/{id}/state`로는 409.
- `pending_approval → failed`는 `POST /api/jobs/{id}/cancel`(사용자 실행 전 취소)로도 된다 — 이 경로는 승인 토큰·만료 시각을 함께 지운다. `state` API로 failed를 넣는 우회로는 토큰을 지우지 않으므로 쓰지 않는다.
- 실행 중(`running`) 취소는 **상태를 바꾸지 않고 접수만** 한다(`cancel_requested_at` 기록, 200). 워커가 모델 호출 전에 보면 호출 없이, 후에 보면 결과를 버리고 `running → failed`로 끝낸다. 취소된 작업은 자동 재실행하지 않는다(아래 "실행 중 취소").

- `done`/`failed`는 끝난 상태라 더 바꿀 수 없다. 같은 상태로 바꾸는 것도 `409`.
- 목록 밖 `state` 문자열은 `400`.
- `failed`로 바꿀 때 `error`를 같이 보내면 저장한다(500자). `code`를 보내면 `errorCode`로 함께 저장한다.

#### 실패 코드(`errorCode`) — "다시 실행해도 되나"

`failed` 작업의 `error` 문구만으로는 "이미 반영됐는지"를 알 수 없다. 그래서 복구·만료로 끝난 작업에는
기계용 이름을 붙인다. **아래 코드가 있으면 새로 실행하기 전에 결과부터 확인한다** — 이미 반영됐다면 다시 실행하는 순간
같은 일이 두 번 일어난다(중복 결제·중복 발송).

| `errorCode` | 언제 | 이미 반영됐을 수 있나 | 문구의 핵심 |
|---|---|---|---|
| `recovery_unknown_result` | 실행 중 서버가 재시작됨(처리 시작됨) | **그럴 수 있다** | 결과가 반영됐는지 확인할 수 없다 · 새로 실행하기 전에 결과부터 확인 · 자동 재실행 안 함 |
| `recovery_cancelled` | 취소 요청을 받은 채 서버가 재시작됨 | 결과는 반영하지 않았지만 모델 호출은 끝났을 수 있다 | 새로 실행하기 전에 결과부터 확인 · 자동 재실행 안 함 |
| `approval_expired` | 승인 유효 시간이 지나 워커가 집기 전에 실행 자격을 잃음(모델 미호출) | 이 작업은 아니다 | 승인 유효 시간이 지나 실행하지 않았다 · 새로 실행 전에 확인 · 자동 재실행 안 함 |
| `cancelled` | 사용자가 실행 전에 취소(승인 대기 중 또는 **슬롯을 기다리는 중**, v0.4.1) | 아니다 | 사용자가 실행 전에 취소했어요 / 실행 전에 취소되어 모델을 호출하지 않았어요 |
| `provider_timeout` | 응답 대기 시간이 끝나 실패로 표시(v0.3.0). daemon 스레드 `join`만 끝난 것 | **알 수 없다** — 모델 호출이 계속됐을 수 있다(작업 객체 `sideEffectUnknown: true`, v0.4.0) | `응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없습니다. 자동 재실행하지 않았습니다` · 그때까지 받은 응답은 `result`에 남는다(부분 결과 · `partial: true`, v0.4.3) |
| `timed_out_after_cancel` | **취소가 먼저 접수된 뒤** 응답 대기 상한이 지나 마감(v0.4.2). 종료 사유는 취소다(타임아웃 문구가 취소를 덮지 않는다) | 결과는 반영하지 않았다. 단 모델 호출은 계속됐을 수 있다(`sideEffectUnknown: true`, evidence에 `timedOutAt`·`status: cancelled`) | 실행 중 취소가 접수된 뒤 응답 대기 시간이 끝나 마감했다 · 결과는 반영하지 않았다 · 자동 재실행 안 함 |
| `slot_timeout` | 앞선 모델 호출이 끝나지 않아 동시 호출 슬롯을 기다리다 상한(`HARU_SLOT_WAIT`, 기본 300초)을 넘겼다(v0.4.0) | 아니다(모델 미호출) | 동시 호출 상한이 비지 않아 실행하지 않았다 · 모델 미호출 · 자동 재실행 안 함 |
| `evidence_write_failed` | 호출 **전** 실행 기록(증거)을 남기지 못해 모델을 부르지 않았다(v0.3.0, fail-closed). v0.4.1부터 **조건부 UPDATE가 0행**(상태·회차 변경)도 같은 코드·미호출 | 아니다(호출 안 함) | 기록 없는 실행은 확인할 수 없어 실행하지 않았다 · DB 상태 확인 뒤 다시 실행 |
| `evidence_incomplete` | 호출 **뒤** 증거 갱신 실패. `state`는 `done`이고 `result`는 남아 있다(v0.3.0) | 결과는 반영됐다(성공) | 관측 기록만 불완전 — 결과는 그대로 쓴다 |
| `orphan_running_no_approval` | 승인을 소비하지 않은 채 `running`으로 남아 있던 행을 워커가 정리(v0.3.0). 옛 행 구제는 `HARU_LEGACY_RESCUE=1`일 때만(v0.4.1) | 아니다(모델 미호출) | 승인 기록 없는 running이라 실행하지 않고 정리 · 모델 호출 없음 |
| `null` | 모델 오류 등 그 밖의 실패 | 실행이 끝나지 않았다 | 한국어 사유만 |

- 한 줄 요약: **`recovery_unknown_result`가 보이면 다시 누르기 전에 결과부터 확인**한다(자동 재실행은 없었고, 두 번 실행이 더 위험하다).
- 작업은 파일 DB(SQLite)에 있으므로 서버를 다시 켜도 남는다.
- 화면 상태 매핑: 서버 `pending_approval` = 승인 대기(닷 v0.2 클라이언트가 그대로 쓴다), `running` = 실행 중,
  `done` = 완료, `failed` = 실패. 예전 이름 `queued`는 서버에서 쓰지 않는다(마이그레이션에서 변환).

### 작업 실행 워커

`running`이 된 작업을 실제로 처리하는 스레드. `server/worker.py`.

```
사용자 approve → run (pending_approval → running)  →  [워커] 클레임 → 모델 호출 → done + result
                                                            └ 실패·타임아웃 → failed + error
```

- 기본 **꺼짐**. `HARU_WORKER=1`일 때 서버 프로세스 안에서 스레드 하나가 돈다(별도 프로세스·외부 큐 없음).
- **무엇을 집나**: `state='running'` + `started_at IS NULL` + `approved_at IS NOT NULL`인 작업 중 가장 오래된 1건.
  **`pending_approval`은 집지 않는다.** 집으면 모델이 만든 작업이 사용자 승인 없이 실행되어 실행 게이트가 무의미해진다.
  상태 이름을 바꾼 뒤에도 조건은 그대로 유효하다 — running은 `/run`이 토큰·해시를 대조한 뒤에만 만든다.
- **중복 실행 방지**: 조건부 UPDATE 한 문장으로만 집는다(`started_at`을 표시로 쓴다).
  스레드·프로세스가 동시에 집어도 정확히 하나만 성공한다.
- **하는 일**: `context.build_context()`로 프롬프트를 만들고 모델을 부른다(provider는 payload에 있으면 그것, 없으면 서버 기본 `auto`).
  응답은 `providers.stream_chat()`으로 조각 단위로 읽는다(v0.4.3 — 타임아웃으로 끊길 때 그때까지 받은 텍스트를 남기기 위해서다). gemini·연구 모델은 형식이 달라 한 번에 받아 한 조각으로 처리한다.
  `subprocess`·shell·파일 쓰기·별도 외부 네트워크 없음. payload의 문자열을 명령으로 해석하지 않는다(모델에 보낼 메시지일 뿐).
- **결과**: 성공하면 `jobs.result`에 응답 본문(최대 20,000자), `state='done'`, `finished_at`. 실패하면 `state='failed'`, `error`에 사람이 읽는 한국어(최대 500자), `result`는 `NULL`이다 — 예외는 타임아웃으로 끊긴 경우 하나뿐이고, 그때는 그때까지 받은 부분 응답이 남는다(아래 "타임아웃 부분 결과"). 복구·만료·취소로 끝나면 `errorCode`도 함께 남는다(위 "실패 코드").
- **승인 창**: 집은 작업의 `approval_expires_at`이 지난 값이면 모델을 부르지 않고 `failed` + `errorCode: approval_expired`로 끝낸다. `/run`이 running으로 올릴 때 만료 시각을 지우므로 정상 경로에는 없고, 옛 행을 막는 안전망이다.
- **타임아웃은 "중단"이 아니다**(v0.3.0, 닷 지적): `HARU_JOB_TIMEOUT`(기본 120초)을 넘기면 워커는 **응답 대기를 그만둘 뿐**이다(daemon 스레드 `join`만 끝난다). 모델 호출은 계속되고 있을 수 있다. 그래서 그 작업은
  `state=failed`, `errorCode=provider_timeout`, `evidence.status=started` + `evidence.timedOutAt`으로 남기고,
  문구에 `응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없습니다. 자동 재실행하지 않았습니다`를 넣는다.
  "작업을 중단했다"고 적으면 거짓이다. 그때까지 받은 텍스트는 버리지 않고 `result`에 남긴다(v0.4.3 — 아래 "타임아웃 부분 결과").
  조각이 하나도 없었으면 `result`는 `NULL`이다.
  - **취소가 먼저 접수됐다면 취소 사유로 마감한다**(v0.4.2): 마지막 취소 확인 뒤·저장 전에 취소가 들어온 경우에는 `errorCode=timed_out_after_cancel`(문구는 취소를 말하고 타임아웃 사실을 덧붙인다)로 남기고, evidence에는 `timedOutAt`(대기 포기 시각)과 `status: cancelled`가 함께 남는다 — 취소도 타임아웃도 사후에 보인다. `sideEffectUnknown`은 여전히 `true`다.
- **타임아웃 부분 결과**(v0.4.3): 워커는 모델 응답을 조각 단위로 읽는다. 그래서 응답 대기를 포기하는 순간에도 **그때까지 받은 텍스트**가 손에 있다.
  그 텍스트는 `result`에 남고 상태는 `failed` 그대로다(부분 응답을 `done`으로 올리지 않는다). 작업 객체에는 `partial: true`,
  `partialChars`(남은 글자 수), `finishReason: "timeout"`이 실리고 `errorCode`는 지금처럼 `provider_timeout`이다. 문구 끝에
  `그때까지 받은 응답 N자는 결과에 남겼습니다.`가 붙고, evidence에는 원문 없이 `partialChars`만 남는다. 조각이 하나도 없었으면
  `result`는 `NULL`, `partial`은 `false`다. 앱은 `partial: true`인 결과를 **완성된 답으로 보여 주거나 이력에 넣지 않는다**.
  - 부분 결과를 남기지 않는 경우: ①**완료 신호 없이 끝난 스트림**(`stream_ended_before_done`) — 우리가 포기한 것이 아니라 잘린 응답이라 v0.4.2의 fail-closed 정책을 따른다 ②**취소가 먼저 접수된 실행** — 결과를 반영하지 않는다는 규칙이 우선이다.
  - gemini·연구 모델은 스트리밍 형식이 달라 응답을 한 번에 받는다. 그 제공자들은 조각이 없으므로 타임아웃이면 `result`가 `NULL`이다(부분 보존은 ollama·groq·openrouter 경로).
- **동시 호출 상한은 1이고, 슬롯은 실제 호출이 끝날 때까지 잡혀 있다**(v0.4.0): 워커는 한 번에 작업 1건을 처리하고, 모델 호출은 `worker.MAX_CONCURRENT_CALLS = 1` 세마포어로 시작을 직렬화한다. 슬롯은 **실제 호출 스레드가 끝날 때** 반납된다 — 타임아웃으로 응답 대기를 포기한 호출이 계속 도는 중이면 다음 작업은 슬롯이 빌 때까지 기다린다(v0.3.0은 바로 놓아서 실제 호출 위에 다음 호출이 올라갔다).
  - 교착 방지 두 겹: ①모든 provider 호출에는 유한한 소켓 타임아웃이 걸린다(`HARU_PROVIDER_TIMEOUT`으로 덮기 가능, 기본 호출별 30~180초) — 응답 없는 hang이 스레드를 영원히 남기지 않는다 ②슬롯 대기에도 상한(`HARU_SLOT_WAIT`, 기본 300초)을 두고 넘기면 `failed` + `errorCode=slot_timeout`(모델 미호출)으로 끝낸다.
  - 관측: `/api/health`의 `worker.callsInFlight`(진행 중 호출)·`worker.slotsHeld`(잡힌 슬롯)·`worker.jobsWaitingSlot`(기다리는 작업). 로그에도 타임아웃 시 `callsInFlight`/`slotsHeld`를 남긴다.
- **늦게 도착한 결과는 evidence에만**(v0.4.0): 타임아웃으로 포기한 호출이 나중에 결과를 내면 `evidence`에 `lateResultAt`·`lateResponseChars`·`lateResponseHmac`만 남긴다. `result`에는 **절대 넣지 않고**, 자동 재실행·자동 반영도 하지 않는다. 워커의 evidence 갱신은 `WHERE id=? AND attempt=?`로 회차를 걸어, 그 사이 재승인으로 2회차가 시작됐으면 1회차의 늦은 결과는 버리고 로그만 남긴다(다른 행을 덮어쓰지 않는다).
- **자동 재시도 금지**: 타임아웃으로 끝난 작업과 **같은 requestId**로 `POST /api/jobs`를 다시 보내면 `409` `code=request_after_timeout`이다(그 모델 호출이 실제로 계속됐을 수 있어 조용히 같은 작업을 돌려주면 "다시 실행됐다"로 읽힌다). 새로 실행하려면 **새 requestId**를 쓴다.
- **증거 기록 실패는 실행 게이트다**(v0.3.0): 호출 **전** `status=started` 기록이 실패하면 **모델을 부르지 않고** `failed` + `errorCode=evidence_write_failed`로 끝낸다(fail-closed — 기록 없는 실행은 나중에 확인할 수 없다). 호출 **뒤** 갱신이 실패하면 실행을 되돌릴 수 없으므로 `result`는 그대로 두고 `errorCode=evidence_incomplete`만 남긴다(로그에 원인).
  - v0.4.1: 이 기록은 **조건부 UPDATE 한 문장**이고 `rowcount == 1`만 성공이다. `WHERE`가 0행이면(슬롯 대기 중 상태·회차 변경) 모델을 부르지 않고 같은 `evidence_write_failed`로 끝낸다 — “예외가 안 났다”를 성공으로 보지 않는다.
- **슬롯을 기다리는 동안의 취소도 반영된다**(v0.4.1): 슬롯을 잡은 **직후** `cancel_requested_at`을 다시 보고, cancelled면 슬롯을 반납하고 모델을 부르지 않고 `failed` + `errorCode=cancelled`(문구 `실행 전에 취소되어 모델을 호출하지 않았어요.`)로 끝낸다. started 증거 기록도 같은 UPDATE에 `cancel_requested_at IS NULL`을 걸어 취소와 기록을 원자적으로 판정한다 — “취소됐는데 started 증거가 남는” 상태도, “취소됐는데 호출이 나가는” 상태도 없다.
- **포기 판정과 호출 스레드 종료는 같은 락에서**(v0.4.1): `join` 만료 뒤 포기 여부를 정할 때 호출 스레드가 이미 끝났다면 포기하지 않고 그 결과를 쓴다. 포기가 먼저 확정되면 스레드는 끝나면서 늦은 결과를 evidence에 남긴다 — “결과는 있는데 어디에도 안 남는” 창을 없앴다(v0.4.0은 그 창이 있었다).
- **옛 running 행 구제는 기본 꺼짐**(v0.4.1): 승인 기록 없이 `running`인 행 중 `attempt=0` + `approved_at`이 있는 옛 행을 `approved_at`으로 구제하는 추정은 **`HARU_LEGACY_RESCUE=1`일 때만** 한다. 기본(미설정)은 추정으로 실행 자격을 만들지 않고 전부 `failed` + `orphan_running_no_approval`로 내린다(모델 미호출). 켰을 때도 `attempt>0` 행은 구제하지 않는다.
- **폴링**: `HARU_WORKER_INTERVAL`(기본 1초), 한 번에 1건.
- **끄기**: 프로세스를 종료하면(`atexit`) 루프가 멈춘다. 워커가 꺼져 있으면 `/run`한 작업은 `running`에 머문다(나중에 워커를 켜면 이어 처리한다).
- **앱에서 결과 받기**: `/run` 응답은 `running`이다. `GET /api/jobs/{id}`를 폴링해 `done`/`failed`가 되면 `result`·`error`를 보여준다.

#### 실행 증거(`jobs.evidence`) — 내부 관측용, 원문 미보관

모델을 부른 작업에는 `jobs.evidence`에 **최소 메타데이터만** JSON 문자열로 남긴다.

```json
{
  "callId": "5c1f...uuid", "status": "returned",
  "provider": "ollama", "model": "qwen2.5:7b-instruct",
  "startedAt": "2026-12-05T10:02:11.204+00:00", "returnedAt": "2026-12-05T10:02:13.881+00:00",
  "cancelledAt": null, "timedOutAt": null,
  "lateResultAt": null, "lateResponseChars": null, "lateResponseHmac": null,
  "requestChars": 1284, "responseChars": 96,
  "responseHmac": "9a2b...64자", "promptHmac": "41f0...64자",
  "hmacVersion": "v1"
}
```

| 필드 | 뜻 |
|---|---|
| `callId` | 호출 1회의 uuid(같은 작업이 다시 실행되면 새 값) |
| `status` | `started`(호출 시작, 응답 없음 — 오류·타임아웃·중단) · `returned`(응답 받음) · `cancelled`(응답을 받았지만 결과를 버림) |
| `provider`·`model` | 실제로 부른 제공자·모델(응답을 받으면 응답의 값, 시작 시점에는 요청 값, `auto`면 `auto`) |
| `startedAt`·`returnedAt`·`cancelledAt` | 호출 시작·응답 도착·취소 확인 시각(UTC ISO, 없으면 `null`) |
| `timedOutAt` | 응답 대기를 포기한 시각(v0.3.0). 값이 있으면 `status`는 `started` 그대로다 — **호출이 중단됐다는 뜻이 아니다**. 취소 뒤 타임아웃(`timed_out_after_cancel`, v0.4.2)이면 `status: cancelled`와 함께 남는다 |
| `lateResultAt` | 타임아웃으로 포기한 호출이 **나중에** 결과를 낸 시각(v0.4.0). 결과는 `result`에 넣지 않는다 |
| `lateResponseChars`·`lateResponseHmac` | 늦은 응답의 길이·키드 HMAC(원문 없음) |
| `requestChars` | 모델에 보낸 프롬프트(system+messages) 글자수 |
| `responseChars` | 받은 응답 글자수(0이면 응답 없음) |
| `responseHmac` | **응답 원문의 키드 HMAC**(HMAC-SHA256, v0.4.0 — v0.3.0의 `responseSha256`을 교체) |
| `promptHmac` | 프롬프트(system+messages 정규화 JSON)의 키드 HMAC |
| `hmacVersion` | 이 값을 만든 키 세대(`HARU_HMAC_VERSION`, 기본 `v1`). 키를 회전하면 올린다 — 회전 전 evidence의 HMAC은 그 뒤 검증할 수 없다 |

- **HMAC을 쓰는 이유**(v0.4.0): "안녕"처럼 저엔트로피한 문장은 sha256 해시도 후보를 대입해 원문을 알아낼 수 있다. 서버만 아는 키로 HMAC하면 키 없이는 되살릴 수 없다. 키는 `HARU_HMAC_KEY` 환경변수 또는 `server/data/.hmac-key`(권한 0600, 없으면 32바이트 랜덤 생성)이고, DB·저장소에 커밋하지 않는다(보존·회전 정책: docs/DECISIONS.md 19).
  - 키 파일 생성은 **임시 파일 + `os.link`**로 원자적이다(v0.4.1) — 동시 기동에서 빈 파일을 읽어 실패하지 않는다.
  - 권한을 0600으로 좁히지 못하면 **경고를 남기고 계속**한다(기본). `HARU_HMAC_STRICT=1`이면 `EvidenceKeyError`로 끝난다(fail-closed). 새로 만든 키는 넓은 권한으로 남기지 않는다(조정 실패 → 항상 fail-closed).
- **보존 기간은 30일**: `jobs.sweep_evidence()`(구현 `server/evidence.py`)가 종료된(`done`/`failed`) 작업 중 `finished_at`(없으면 updated_at·created_at)이 30일 지난 행의 `evidence`만 NULL로 지운다. 서버 기동(`migrate`) 때 한 번 돈다. `result`·`error`·`state`는 사용자 화면의 기록이라 건드리지 않는다.
  - 시각 비교는 **`datetime()`으로 정규화**한다(v0.4.1). migrate가 채운 `created_at`(`YYYY-MM-DD HH:MM:SS`)과 cutoff(ISO `…T…+00:00`)를 문자열로 비교하면 공백 < 'T'라 경계 당일이 최대 하루 일찍 지워졌다. 해석할 수 없는 시각은 NULL이 되어 비교가 성립하지 않으므로 지우지 않는다(모르는 시각을 "오래됐다"로 단정하지 않는다).

- **모델 응답 원문을 evidence에 저장하지 않는다.** 모델 응답은 외부 부작용의 영수증이 아니고, 원문을 따로 보관하면 유출·보존 정책 문제가 생긴다. 원문은 `result`(사용자에게 보여 줄 답)에만 있고, evidence에는 해시·글자수·시각만 남는다.
- **API로 내보내지 않는다**: 작업 객체·목록·승인 응답 어디에도 `evidence` 키가 없다(내부 관측용). 필요하면 서버 DB(`SELECT evidence FROM jobs WHERE id=?`)로 본다.
- 결과를 버리는 경로(호출 뒤 취소)에도 남는다 — `status: "cancelled"` + `returnedAt`·응답 해시. 호출 **전**에 `status: "started"`를 먼저 기록하므로, 호출 도중 프로세스가 죽어 재시작 복구가 `recovery_unknown_result`로 내린 작업도 "호출은 시작됐고 응답은 못 받았다"가 남는다.
- **기록 실패는 공짜가 아니다**(v0.3.0): 호출 전 기록 실패는 `evidence_write_failed`로 **모델을 부르지 않는다**(fail-closed). 호출 뒤 갱신 실패는 실행을 되돌릴 수 없으므로 결과를 남기고 `evidence_incomplete`로 표시만 한다 — 앞으로 외부 부수효과를 내는 작업에서는 기록 실패가 곧 감사 불가 실행이 되므로, 그 전에 게이트로 옮겼다.

### 실행 중 취소 — A-11

사용자가 실행 중인 작업을 취소하면 서버는 **상태를 바꾸지 않고 접수만** 한다. 앱이 워커 스레드를 죽일 수 없기 때문에, 실행을 아는 쪽(워커)이 안전한 지점에서 정리한다.

```
POST /api/jobs/{id}/cancel  (state='running')
  → 200 {"ok": true, "id": 3, "state": "running", "cancelRequestedAt": "2026-12-05T09:31:02.114+00:00", ...}
  → 워커: 모델 호출 전에 보면 호출하지 않고 failed / 호출 뒤에 보면 결과를 버리고 failed
```

| 보는 지점 | 결과 | `error` |
|---|---|---|
| 클레임 직후·provider 호출 전(context 조립 뒤 다시 확인) | provider를 **호출하지 않음**, `failed` | `실행 전에 취소되어 모델을 호출하지 않았어요.` |
| **동시 호출 슬롯을 잡은 직후**(v0.4.1 — `HARU_SLOT_WAIT`까지 기다리는 동안 들어온 취소) | provider를 **호출하지 않음**, `failed` | `실행 전에 취소되어 모델을 호출하지 않았어요.` |
| provider 호출이 끝난 뒤(응답을 받은 뒤) | 응답을 **저장하지 않음**(`result` NULL), `failed` | `실행 중 취소되었어요. 모델 호출은 이미 끝났고, 결과는 반영하지 않았습니다.` |
| **실패로 마감하기 직전**(v0.4.2 — 마지막 취소 확인 뒤에 취소가 들어온 경우) | 실패 사유 대신 **취소 사유로** `failed`. 타임아웃이었으면 `errorCode=timed_out_after_cancel` + evidence에 `timedOutAt` | `실행 중 취소되었어요. …` 또는 `실행 중 취소가 접수된 뒤에 응답 대기 시간이 끝나 …` |

- 취소로 끝난 작업의 `errorCode`는 `cancelled`다(재시작 복구로 정리된 취소는 `recovery_cancelled`, 취소 뒤 타임아웃은 `timed_out_after_cancel`).
- **실패 경로도 취소를 본다**(v0.4.2): 실패(`failed`)로 쓰는 UPDATE의 WHERE에도 `cancel_requested_at IS NULL`을 걸고, 0행이면 취소가 접수된 것으로 보고 같은 문장을 취소 조건(`cancel_requested_at IS NOT NULL`)으로 다시 실행한다. 사용자가 먼저 취소한 작업이 "시간 초과"·"제공자 오류"로 마감되어 취소가 묻히지 않게 한다. 실행 전 취소 문구(`실행 전에 취소되어 모델을 호출하지 않았어요.`)는 그대로 유지된다.

- 두 경우 모두 `finished_at`을 남기고 `state='failed'`, `result=NULL`이다. **새 state는 만들지 않는다.**
- 결과 저장도 원자적이다. `done`으로 쓰는 UPDATE의 WHERE에 `cancel_requested_at IS NULL`을 걸어, 확인과 저장 사이의 짧은 틈에 취소가 들어와도 `done`으로 저장되지 않는다(그때는 같은 취소 문구로 `failed`).
- **started 증거도 같은 문장에서 취소와 갈린다**(v0.4.1): 호출 전 기록 UPDATE는 `… AND state='running' AND attempt=? AND cancel_requested_at IS NULL`이고, 0행이면 모델을 부르지 않는다. 그래서 "취소된 작업에 started 증거가 남는" 상태가 없다.
- **자동 재시도·자동 재실행은 없다.** 취소로 끝난 작업은 `running`이 아니므로 워커가 다시 집지 않고, `/run`도 409다.
- `cancel` 응답의 `state`가 `running`인 것은 "아직 워커가 정리하기 전"이라는 뜻이다. 화면은 `cancelRequestedAt`이 있으면 "취소 중"으로 보여 주고, 폴링에서 `failed`가 되면 `error`를 보여 준다.
- 같은 작업을 다시 취소해도 200이고 `cancelRequestedAt`은 처음 요청 시각을 유지한다(더블탭·재시도로 오류를 보이지 않게).
- `pending_approval` 취소는 이 경로가 아니라 즉시 `failed`(문구 `사용자가 실행 전에 취소했어요.`, 토큰·만료 시각 NULL)다. 두 경우 모두 `cancelRequestedAt`이 남는다.
- **한계(정직하게)**: 취소는 **아직 일어나지 않은 부수효과를 막는** 장치다. 모델 호출 자체는 이미 끝났을 수 있고(그 경우 결과를 저장하지 않을 뿐), 모델이 외부 API를 불러 무언가를 이미 바꿨다면 되돌리지 못한다. 하루의 워커는 모델 호출 외의 외부 쓰기를 하지 않으므로 실제 부수효과는 `result` 저장 하나뿐이다.
- 워커가 꺼져 있으면 취소된 `running` 작업은 `running` + `cancelRequestedAt`으로 남는다(워커를 켜면 집어 정리한다 — provider는 부르지 않는다). 그 상태로 서버가 재시작되면 아래 재시작 복구가 `failed`로 내린다.
- 워커가 취소 확인을 DB 오류로 못 하면 그 사실만 로그에 남기고 진행한다(확인 못 한 것을 취소로 단정해 사용자가 연 작업을 버리지 않는다).


### 재시작 복구

서버가 죽었다 다시 켜지면, 처리 중이던 작업의 결과는 알 수 없다. 기동할 때(`migrate()` 안, 서버 시작 시 한 번) 다음 규칙으로 정리한다.

| 재시작 전 상태 | 기동 뒤 | 이유 |
|---|---|---|
| `running` + `started_at` 있음(워커가 모델을 부르기 시작함) | `failed` + `result` NULL + `finished_at` = 복구 시각 | 실제로 반영됐는지 알 수 없다. **자동으로 다시 실행하지 않는다** |
| `running` + `started_at` NULL(승인·실행만 되고 워커가 아직 안 집음) | 그대로 `running` | 워커가 이어서 집으면 된다(승인을 소비한 행이면). 승인을 소비하지 않은 행은 아래 |
| `running` + `approval_consumed_at` NULL(승인 없이 실행 중이 된 행) | 워커가 집기 전에 `failed` + `errorCode: orphan_running_no_approval` | 승인 없이 실행된 작업은 실행하지 않는다(모델 미호출). **옛 행 구제는 기본 꺼짐**(v0.4.1) — `HARU_LEGACY_RESCUE=1`일 때만 `attempt = 0` + `approved_at` 있는 행을 `approved_at`으로 채워 running을 유지한다. 기본은 추정으로 실행 자격을 만들지 않고 전부 failed로 내린다. `attempt > 0`인데 consumed가 NULL이면 언제나 진짜 비정상이다(`/run`은 둘을 같이 쓴다) |
| `pending_approval` · `done` · `failed` | 그대로 | — |

- 복구된 작업의 `error`는 "실패했으니 다시 눌러라"가 아니라 **"결과가 반영됐을 수 있으니 새로 실행하기 전에 확인하라"**는 뜻이다.
  `errorCode`는 `recovery_unknown_result`다:
  `실행 중 서버가 재시작되어 결과가 반영됐는지 확인할 수 없어요. 이미 반영됐다면 새로 실행하는 순간 같은 일이 두 번 일어나니, 새로 실행하기 전에 결과부터 확인해 주세요. 자동으로 다시 실행하지 않았습니다.`
  실행 중 취소 요청이 있던 작업(`cancel_requested_at` 있음)은 `errorCode: recovery_cancelled` + `취소 요청 뒤 서버가 재시작되어 결과를 반영하지 않았어요. 다만 모델 호출은 이미 끝났을 수 있으니, 새로 실행하기 전에 결과부터 확인해 주세요. 자동으로 다시 실행하지 않았습니다.`가 남는다 — 결과를 반영하지 않았다는 사실은 같고 그쪽이 더 정확하다.
- 승인 유효 시간이 지난 채 워커가 집은 작업(`running` + `approval_expires_at` 과거 — 정상 경로에는 없고 옛 행·다른 기록 경로가 남긴 행)은
  모델을 부르지 않고 `failed` + `errorCode: approval_expired`로 끝낸다.
- 왜 자동 재실행을 안 하나: 같은 일이 두 번 일어나는 쪽(중복 결제·중복 발송)이 한 번 안 된 것보다 위험하기 때문이다. 사용자가 실제 결과를 확인한 뒤 다시 승인한다.
- 기동 로그에 정리한 건수를 남긴다: `[jobs] 재시작 복구: 실행 중이던 작업 N건을 failed로 정리했습니다(자동 재실행 안 함).`
- 같은 처리를 `server/jobs.py`의 `recover_orphans(con)`이 한다(테스트에서 직접 부를 수 있다).
- **NULL의 두 얼굴**(v0.3.0): `/run`이 running으로 올릴 때 `approval_expires_at`을 지우므로 정상 running 행의 그 값은 NULL이다. 같은 NULL이 "승인 없이 running이 된 행"과 구별되지 않던 문제를 `approval_consumed_at`으로 닫았다 — 정상 running 행은 반드시 값이 있고, `running` + NULL은 비정상이다. 기동 로그·`/api/health`의 `db.orphanRunning`에 그 수가 실린다.

### 작업 큐 상태 저장 위치

`server/schema.sql`의 `jobs` 테이블. 예전 DB에는 `migrate()`가 `request_id`·`conversation_id`·`error`·`error_code`·
`approval_token`·`approved_at`·`approved_hash`·`approval_expires_at`·`approval_consumed_at`·`result`·`started_at`·`finished_at`·`evidence` 컬럼과 `request_id` 유니크 인덱스를 붙인다
(시작할 때 자동, 여러 번 실행해도 안전, 기존 행은 그대로 남는다 — 승인 이력이 없는 예전 작업은 `approved: false`,
워커가 처리한 적이 없는 작업은 `result: null`로 읽힌다).

- 상태 이름 개명(`queued` → `pending_approval`)은 SQLite의 CHECK 제약을 ALTER로 바꿀 수 없어
  `migrate()`가 jobs 테이블을 새로 만들어 행을 옮기고(이름을 `jobs`로 되돌린다) 처리한다. 기존 `queued` 행은
  `pending_approval`로 이전되고, id·데이터는 보존되며 AUTOINCREMENT도 이어진다. 여러 번 실행해도 안전하다.
  실행 중이던(`running`) 행은 상태를 그대로 둔다(워커가 있으면 이어 처리, 없으면 running에 머문다).
- 예전 버전에서 **승인만 해 두고 아직 실행하지 않은** 작업은 `approved_hash`가 없다. `/run`이 409(새로 승인)로
  거부하므로, 화면에서 다시 승인받아야 실행된다(승인한 적 없는 내용이 실행되는 것보다 안전한 쪽).
- `approval_expires_at`이 없던 버전의 승인 기록은 NULL로 채워진다. 그 상태로 `/run`하면 fail-closed 규칙으로 409 `approval_expired`이므로 **다시 승인**해야 실행된다(신선함을 증명할 수 없는 승인은 실행하지 않는다).
- `evidence`가 없던 버전의 작업은 NULL로 채워지고, API 응답에는 어차피 나오지 않는다.

## 4. 제공자 정책

제품 런타임의 기본값은 **local-only**다. `HARU_ALLOW_EXTERNAL`은 **개발·검수 전용** 스위치이고, 제품 기본 동작을 바꾸는 설정이 아니다.

| 제공자 | 조건 | 비고 |
|---|---|---|
| `ollama`(로컬) | 기본. **자동 선택(auto)의 유일한 후보** | 키 불필요 |
| `gemini`/`groq`/`openrouter` | `HARU_ALLOW_EXTERNAL=1`(개발·검수 전용) + 키 + **직접 선택** | 자동 선택으로는 절대 고르지 않는다. 플래그가 없으면 직접 지정도 거절 |
| `openai_compatible`(연구용) | `HARU_ENABLE_RESEARCH=1` + 명시 선택 | **자동 후보에 절대 없음** |

유료 제공자(OpenAI·Anthropic·Azure)는 호출 경로 자체가 없다(400).

| 규칙 | 동작 |
|---|---|
| 기본(미설정)에서 외부 provider 선택 요청 (`/api/chat` body `provider`가 `gemini`·`groq`·`openrouter`) | **400** + `{"error": "외부 AI 호출이 꺼져 있어요. …", "code": "external_not_allowed"}` |
| `HARU_ALLOW_EXTERNAL=1` | 외부 provider 직접 선택이 통과한다(개발·검수용). 이때만 키를 쓴다 |
| `auto`(`provider` 없음·`HARU_PROVIDER` 비움) | **플래그와 상관없이 로컬 고정**. 로컬이 없으면 503이고 외부로 자동 전환하지 않는다 |
| 외부 provider 실패(401·429·5xx) | 그 오류 그대로 끝난다. 로컬·다른 제공자로 **자동 폴백 없음** |
| 작업(`POST /api/jobs`의 `payload.provider`) | 생성은 막지 않는다(승인 화면이 본 내용 그대로). 실행 시 워커가 정책 오류로 `failed` + 한국어 사유를 남기고, 로컬로 대체하지 않는다 |

- `/v1`(OpenAI 호환)의 오류 모델은 따로다: 외부 provider를 직접 골랐는데 플래그가 꺼져 있으면 **403 `policy_blocked`**를 낸다(§7 오류 요약, 기존 계약 유지). 같은 정책을 `/api/chat`은 앱 계약에 맞춰 400 `external_not_allowed`로 알린다.
- 자동 선택이 로컬 고정인 이유: 모델·요금·데이터가 사용자의 의사 없이 외부로 나가지 않게 하기 위해서다. 외부는 설정에서 그 제공자를 직접 골랐을 때만 쓴다.

### 로컬 provider 주소 제한 (v0.3.0, 닷 지적)

`HARU_ALLOW_EXTERNAL`이 꺼져 있어도 `OLLAMA_HOST`(또는 `HARU_RESEARCH_URL`)를 원격 URL로 바꾸면 대화가 밖으로 나간다.
그래서 로컬 provider 주소는 **이 컴퓨터(loopback)** 또는 **명시 허용 목록**만 받는다.

| 항목 | 규칙 |
|---|---|
| 허용 | 호스트가 `127.0.0.1` · `::1` · `localhost` (포트·경로 무관) 또는 `HARU_LOCAL_ENDPOINTS`에 적은 호스트 |
| 거절 | 그 밖의 주소 — `400` + `{"error": "로컬 모델 주소가 이 컴퓨터(loopback)가 아니어서 사용하지 않았어요: …", "code": "local_endpoint_not_loopback"}` |
| 검사 시점 | 설정값을 실제로 쓰는 시점(`providers.ollama_host()`·`research_url()`). auto 선택도 로컬이 없으면 503이 아니라 이 400으로 끝난다(원격으로 나가지 않는다) |
| 상태 | `/api/health`의 `policy.localEndpointOk`(bool)와 `policy.localEndpointIssues`(사람이 읽는 문제 목록) |

- `/api/chat`이 이 거절을 내면 응답 `code`가 `local_endpoint_not_loopback`이다(다른 제공자로 대체하지 않는다).

#### 로컬 모델 오류 코드 (v0.4.2)

| 상황 | 상태 | `code` (응답 본문 또는 오류 프레임) | 문구의 핵심 |
|---|---|---|---|
| ollama 데몬이 꺼져 있다(loopback 포트에 연결 실패) | `503` | `local_model_unreachable` | 로컬 모델에 연결하지 못했어요 · ollama가 켜져 있는지 확인 |
| 데몬은 살아 있지만 그 모델이 없다(`/api/chat` 404) | `503` | `model_not_installed` | 로컬에 '<모델>' 모델이 없어요 · `ollama pull <모델>` |

- 둘 다 **다른 제공자로 대체하지 않는다**(자동 폴백 없음). `/v1`은 OpenAI 오류 모델을 유지하므로 같은 상황에 `503 model_unavailable`을 낸다.
- 둘을 나누는 이유: 앱이 할 일이 다르다 — 전자는 "ollama를 켜라", 후자는 "모델을 받아라".
- 허용 목록은 개발·검수에서 다른 기기의 로컬 모델을 부를 때만 쓴다(`HARU_LOCAL_ENDPOINTS=192.168.0.10`). 제품 기본값은 비어 있다(loopback만).

#### 프록시·리다이렉트 차단 (v0.4.0, 세 AI 검토 공통 지적)

loopback 검사만으로는 부족하다 — HTTP는 **프록시**와 **리다이렉트**로도 밖으로 나간다.

| 탈출구 | 막는 법 | 끝나는 방법 |
|---|---|---|
| 환경 프록시(`http_proxy`·`https_proxy`·`HTTP_PROXY`·`HTTPS_PROXY`) | 로컬 호출은 프록시 맵이 빈 opener(`ProxyHandler({})`)로 연다 — 환경변수를 읽지 않는다(NO_PROXY 강제와 같은 효과) | 프록시로 가지 않고 직접 연결(성공하면 정상 응답) |
| 리다이렉트(3xx) | 리다이렉트 핸들러를 끈다 — `Location`을 따라가지 않는다 | `502` + `{"code": "local_endpoint_redirected"}`, 문구에 대상 주소 |

- 대상: `OLLAMA_HOST`로 가는 호출(/api/tags 상태 확인·/api/chat·스트리밍)과 `HARU_RESEARCH_URL`로 가는 호출.
- **소켓 타임아웃은 항상 유한값**이다: `/api/chat`은 180초, 연구 서버는 30초, 상태 확인은 1.5초. `HARU_PROVIDER_TIMEOUT`(1~600초)을 넣으면 모든 모델 호출에 그 값이 우선한다 — 응답 없는 hang이 호출 스레드를 영원히 남겨 동시 호출 슬롯을 잡고 있지 않게. (타임아웃은 "중단"이 아니라 "대기 포기"다 — 위 워커 설명 참고.)

## 5. 연구용 로컬 모델(openai_compatible) 붙이는 법

`vendor/research-adapter/`의 자체 학습 모델(v0.2)을 OpenAI 호환 서버로 띄워 붙인다.

```bash
cd vendor/research-adapter
python serve.py --checkpoint continued.pt          # 127.0.0.1:8766, 루프백 전용
# 다른 터미널
HARU_ENABLE_RESEARCH=1 python3 server/app.py       # 그리고 앱 설정에서 이 모델을 직접 선택
```

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `HARU_ENABLE_RESEARCH` | (꺼짐) | `1`이어야 이 제공자를 쓸 수 있다 |
| `HARU_RESEARCH_URL` | `http://127.0.0.1:8766` | serve.py 주소 |
| `HARU_RESEARCH_MODEL` | `haru-tiny-ab-v02` | 체크포인트의 모델 id |

호출 형태: `POST {base}/v1/chat/completions`에
`{"model": "...", "messages": [{"role": "user", "content": "<사용자 메시지>"}], "stream": false, "temperature": 0, "max_tokens": 4}`.
응답은 `choices[0].message.content`.

**제약(중요)**
- 이 모델은 `큰 수 선택: A=n, B=m` / `작은 수 선택` / `짝수 선택` 형식만 처리한다.
  일반 대화·페르소나·기억·도구·스트리밍은 지원하지 않고, 지원 밖 요청은 `400`이다.
  그래서 이 제공자에는 system 프롬프트·대화 이력·기억을 보내지 않는다(보내면 serve.py가 400으로 거절).
- 응답의 `provider`는 `openai_compatible`, `model`은 `haru-tiny-ab-v02`로 실제 사용처를 그대로 표기한다.
- serve.py가 꺼져 있으면 `503` + "연구용 로컬 모델이 꺼져 있습니다. `python serve.py --checkpoint continued.pt`로 켜 주세요" —
  **다른 제공자로 폴백하지 않는다.**
- 운영 두뇌로 자동 전환하지 않는다. 실제 대화는 계속 Ollama를 쓴다.
- `continue.pt` 추론에는 PyTorch가 필요하다(이 작업 환경에는 torch가 없어 실제 추론은 실행하지 못했다. 가짜 서버로 API 형태만 검증).

## 6. 환경변수 요약

| 이름 | 기본 | 설명 |
|---|---|---|
| `HARU_HOST` (예전 `HOST`) | `127.0.0.1` | 바인딩 주소 |
| `HARU_PORT` (예전 `PORT`) | `8000` | 포트 |
| `HARU_TOKEN` | 없음 | 있으면 모든 `/api/*` 인증. 외부 바인딩 시 필수 |
| `HARU_ORIGINS` | 없음 | 추가 CORS 허용 오리진(쉼표 구분) |
| `HARU_ALLOW_EXTERNAL` | 꺼짐 | **개발·검수 전용.** `1`이면 무료 외부 API를 직접 선택할 수 있다. 제품 기본값은 local-only이고 auto는 이 플래그와 무관하게 로컬 고정 |
| `HARU_ENABLE_RESEARCH` | 꺼짐 | `1`이면 연구용 로컬 모델 허용 |
| `HARU_DB` | `server/data/app.db` | SQLite 파일 경로 |
| `HARU_WORKER` | 꺼짐 | `1`이면 승인·실행된 작업을 처리하는 워커 스레드를 켠다 |
| `HARU_WORKER_INTERVAL` | `1` | 워커 폴링 간격(초). 0.01~60으로 제한 |
| `HARU_JOB_TIMEOUT` | `120` | 작업 1건의 모델 호출 제한 시간(초). 0.1~3600으로 제한 |
| `HARU_SLOT_WAIT` | `300` | 동시 호출 슬롯을 기다리는 상한(초, v0.4.0). 0.1~3600. 넘기면 `failed` + `code=slot_timeout`(모델 미호출) |
| `HARU_PROVIDER_TIMEOUT` | 없음 | 모든 provider 호출의 소켓 타임아웃(초, v0.4.0). 1~600. 없으면 호출별 기본(30~180초) |
| `HARU_HMAC_KEY` | 없음 | evidence HMAC 키(v0.4.0). 있으면 이 값을 쓴다(키 파일보다 우선) |
| `HARU_HMAC_KEY_PATH` | `server/data/.hmac-key` | HMAC 키 파일 경로. 없으면 32바이트 랜덤 생성·권한 0600 |
| `HARU_HMAC_VERSION` | `v1` | 키 세대 이름 — evidence의 `hmacVersion`에 기록. 키를 회전할 때 올린다 |
| `HARU_HMAC_STRICT` | 꺼짐 | `1`이면 **기존** 키 파일 권한을 0600으로 좁히지 못했을 때 경고 대신 `EvidenceKeyError`(fail-closed). 새로 만드는 키는 이 값과 무관하게 항상 fail-closed(v0.4.1) |
| `HARU_LEGACY_RESCUE` | 꺼짐 | `1`이면 승인 없이 `running`인 옛 행(`attempt=0` + `approved_at`)을 `approved_at`으로 구제한다. **출처가 확인된 DB에서만** 켠다 — 기본은 구제 없이 `failed` + `orphan_running_no_approval`(v0.4.1) |
| `HARU_APPROVAL_TTL_SEC` | `1800` | 승인 유효 시간(초). 만료 뒤 `/run`은 409 `approval_expired`. 0 이하·해석 불가는 1800 |
| `OLLAMA_HOST` / `OLLAMA_MODEL` | `http://127.0.0.1:11434` / `qwen2.5:7b-instruct` | 로컬 모델. **주소는 loopback만**(아니면 400 `local_endpoint_not_loopback`) |
| `HARU_LOCAL_ENDPOINTS` | 없음 | 로컬 provider 예외 허용 목록(쉼표 구분 호스트). 비우면 loopback만 |
| `HARU_TOKEN_PREVIOUS` | 없음 | **토큰을 교체할 때** 옛 토큰(쉼표 구분). 기동(migrate) 때 옛 소유자로 묶인 대화방을 지금 토큰 소유자로 옮긴다(v0.4.0). 옮긴 뒤에는 지워도 된다 |
| `HARU_PROVIDER` | 없음 | `/v1`에서 `model: "haru"`일 때 쓸 제공자(`ollama`·`gemini` 등). 비우면 auto(로컬 우선) |

## 7. OpenAI 호환 엔드포인트 (`/v1/*`) — Open WebUI가 붙는 입구

화면(Open WebUI 등)이 하루에게 말을 거는 경로. 인격·기억·이력·승인은 전부 서버가 쥔다.

| 메서드·경로 | 설명 |
|---|---|
| `GET /v1/models` | `{"object":"list","data":[{"id":"haru","object":"model","created":<epoch>,"owned_by":"haru"}]}` |
| `GET /v1/models/haru` | 모델 객체 하나(위 `data[0]`) |
| `POST /v1/chat/completions` | 대화 한 번. 비스트림 JSON 또는 `stream: true`면 SSE |

- **인증**: `/api/*`와 같은 규칙. `HARU_TOKEN`이 있으면 `Authorization: Bearer <토큰>` 또는 `X-Haru-Token`이 필요하다.
  Open WebUI의 연결 설정 `API Key` 칸에 `.haru-token` 값을 넣으면 된다.
- **오류 모양**(OpenAI 호환):
  `{"error": {"message": "...", "type": "invalid_request_error|authentication_error|server_error", "param": null, "code": "..."}}`
- **CORS**: `/api/*`와 같은 허용목록. Open WebUI를 `:3000`에서 띄웠다면 `HARU_ORIGINS=http://localhost:3000`.
  `/v1/*` `OPTIONS` 프리플라이트도 응답하고 허용 헤더에 `x-haru-conversation`이 들어 있다.

### 요청

```json
{"model":"haru","messages":[{"role":"user","content":"안녕"}],"stream":true,"user":"..."}
```

- `messages`: 마지막 항목이 `user`여야 한다(아니면 400). `content`는 문자열 또는
  `[{"type":"text","text":"..."}]`(이미지·파일 파트는 버린다). `system`/`developer`/`tool` 메시지는
  받기만 하고 버린다 — 인격과 기억은 서버가 정한다.
- `model`: `haru`(기본)면 서버 기본 제공자(`HARU_PROVIDER`, 없으면 auto=로컬 우선).
  `ollama`·`gemini` 같은 제공자 이름이면 그 제공자로(정책에 막히면 403/503).
  올라와 있는 Ollama 모델 이름(`qwen3:4b` 등)이면 그 모델로. 모르는 값은 404 `model_not_found`.
  **다른 제공자로 자동 폴백하지 않는다.**
- `stream`: `true`면 SSE, `false`/생략이면 JSON 한 번.
- `user`: 받기만 하고 무시한다. 방 id를 정하지 않는다(사람 식별자라 그 사람의 모든 대화가 한 방에 붙는다 — 아래 "대화방").
- `temperature`·`max_tokens`·`stream_options` 같은 나머지 필드는 받기만 하고 무시한다(모델 호출 값은 서버가 정한다).
- 메시지 상한 4,000자. 이 상한과 이력 20건은 **글자·개수** 상한이고 토큰 상한이 아니다(docs/DECISIONS.md 40) — 컨텍스트를 넘기면 제공자 오류를 그대로 돌려준다.

### 대화방 — id는 서버가 발급하고, 클라이언트가 되보낸다

```
① X-Haru-Conversation 헤더  →  ② 클라이언트 대화 헤더(X-OpenWebUI-Chat-Id)  →  ③ 서버가 새 id 발급(server_new)
```

| 순위 | 입력 | 규칙 |
|---|---|---|
| ① | `X-Haru-Conversation: <id>` | `^[A-Za-z0-9_-]{1,64}$`만 받는다. 위반(경로 문자 `/`·공백·점·물음표, 64자 초과, 빈 값)은 **400** `invalid_conversation_id` |
| ② | `X-OpenWebUI-Chat-Id: <chat_id>` | Open WebUI가 대화마다 보내는 값(UUID). 우리 형식이면 그대로, 아니면 `conv_<16hex>`(sha256)로 정규화 — 같은 값이면 같은 방, 다른 값이면 다른 방 |
| ③ | 둘 다 없음 | **서버가 새 방 id를 발급**한다(`conv_<16hex>`, 추측 불가. 요청 내용에서 유도하지 않는다). 응답의 `x_haru.conversationSource`는 **`server_new`** 다 |

#### 대화방 소유권 (v0.3.0, 닷 지적)

헤더로 받은 임의의 id를 그대로 방 id로 쓰면, **남의 방 id를 아는 사람이 그 이력을 이어받을 수 있다**. 그래서 방 id를
**소유자(인증 주체)와 묶어** 저장하고(`conversations.owner`), 같은 id로 다른 소유자가 오면 방을 넘기지 않는다.

| 상황 | 동작 |
|---|---|
| 같은 소유자·같은 id | 같은 방(이력 이어짐). 응답 `x_haru.contextContinued: true` |
| 다른 소유자·같은 id | **400** `code=conversation_owner_mismatch` (이력·문맥을 넘기지 않는다). `GET /api/conversations/{id}/messages`도 같은 400 |
| 소유자 기록이 없는 옛 방 | 첫 접근 때 그 요청의 소유자로 채운다(기존 이력은 그대로 — 단일 사용자 서버의 마이그레이션). 토큰 없이 쓰던 시절의 방(`owner='local'`)도 같다 — 토큰을 처음 켰을 때 기존 대화가 막히지 않게 |
| 헤더 없음 | 새 방(`conversationSource=server_new`, `contextContinued: false`) — **문맥을 이어받았다고 표시하지 않는다** |

- **이 서버는 단일 사용자 토큰 하나(`HARU_TOKEN`)만 지원한다.** 다중 사용자·세션별 분리(사용자 계정, 권한, 토큰별 데이터 분리)는 **범위 밖**이다. 소유자 값은 그 토큰의 sha256 앞 16자(`token_…`) 또는 토큰이 없을 때 `local`이고, 토큰 원문은 DB에 저장하지 않는다.
  즉 소유권은 "한 서버를 여러 사람이 함께 쓰는 경우"를 위한 장치가 아니라, **토큰이 바뀌었거나 다른 기기에서 온 요청이 이전 방을 이어받지 못하게** 하는 경계다.
- `conversations.owner` 컬럼이 없던 DB는 `migrate()`가 붙인다(기존 행은 NULL → 첫 접근에 채움).

#### 등록 경쟁·토큰 교체 (v0.4.0)

- **동시 첫 요청**: 같은 새 방 id로 두 소유자가 **동시에** 첫 요청하면, 방 생성은 `INSERT … ON CONFLICT DO NOTHING`으로 원자적이다 — 정확히 한 명만 `new`가 되고 다른 쪽은 400 `conversation_owner_mismatch`다. (v0.3.0은 "행이 없으면 통과" 뒤에 저장해서, 진 쪽 메시지가 이긴 쪽 방에 섞을 수 있었다.)
- **토큰 교체**: 소유자가 토큰 해시라 `HARU_TOKEN`을 바꾸면 그 전에 만든 방은 잠긴다(의도된 경계). 교체 직후 **한 번** `HARU_TOKEN_PREVIOUS=<옛 토큰>`을 넣고 기동하면 `migrate()`가 옛 소유자로 묶인 방을 지금 토큰 소유자로 옮긴다(기동 로그에 옮긴 건수). 그 뒤에는 환경변수를 지워도 된다. 옮기기는 멱등이다.
  - 현재 요청에 토큰이 없으면(`local`) 옮기지 않는다 — 어느 소유자로 옮길지 정할 수 없다.
  - 옮긴 뒤에는 옛 토큰으로는 그 방에 더 접근할 수 없다(소유자가 이미 새 값으로 바뀌었다).


- **계약**: 응답으로 받은 `X-Haru-Conversation` 헤더(또는 본문 `conversationId`)를 다음 요청의
  `X-Haru-Conversation` 헤더에 그대로 넣어야 같은 방이 이어진다. 넣지 않으면 **매 요청이 새 방**이 된다
  (대화는 되지만 우리 DB 이력이 그 요청 안에서만 산다).
- **첫 발화 해시 시드는 없다**(v0.1.9에서 제거). 예전에는 `user`+첫 발화 해시로 방을 정해서, 둘 다 "안녕"으로
  시작한 두 대화가 한 방을 공유해 이력이 섞였다. `user` 필드는 이제 받기만 하고 방 id를 정하지 않는다.
- Open WebUI는 `X-Haru-Conversation`을 되보내지 않는다. 대신 ②를 쓴다 — Open WebUI의
  `backend/open_webui/routers/openai.py` `get_headers_and_cookies()`는
  `if ENABLE_FORWARD_USER_INFO_HEADERS and user:` 안에서 `metadata.chat_id`가 있으면
  `headers["X-OpenWebUI-Chat-Id"] = metadata.chat_id`를 붙인다(소스 a7271532의 141~142행, 실제 수신 헤더 예: GitHub 토론 #23384).
  **기본값(설정 꺼짐)이면 이 헤더가 오지 않으므로** Open WebUI에 붙일 때는 `ENABLE_FORWARD_USER_INFO_HEADERS=true`를
  켜는 것이 좋다 — 안 켜면 요청마다 새 방이 되어 우리 DB 이력이 한 턴씩만 남는다(대화 자체는 클라이언트가 보낸
  `messages` 시드로 이어진다).
- 이력은 **우리 DB 기준**으로 다시 조립한다(`server/context.py`의 `build_context` 한 곳).
  클라이언트가 보낸 `messages` 전체를 모델에 밀어넣지 않는다. 그 방이 비어 있는 첫 요청에서만
  클라이언트 이력을 1회 시드로 쓰고, 그 뒤로는 DB만 본다(같은 발화가 두 번 들어가지 않는다).
- 비스트림 응답: 헤더 `X-Haru-Conversation` + 본문 `conversationId` + `x_haru.conversationId`.
  `x_haru.conversationSource`가 `header`·`client`·`server_new` 중 어디서 정해졌는지 알려 준다(연결 진단용).
  `x_haru.contextContinued`는 이 방의 이력이 우리 DB에 **있었는지**다 — `server_new`는 항상 `false`다(문맥 손실을 성공으로 표시하지 않는다).
- 스트리밍: **SSE 헤더를 보내기 전에** 방 id를 확정해 `X-Haru-Conversation` 응답 헤더로 먼저 내보내고,
  모든 `data:` 청크에도 `conversationId`를 싣는다(헤더를 벗기는 중계 프록시 대비). 각 청크에는 `conversationSource`·`contextContinued`도 함께 실린다.
- 허용 오리진에는 `Access-Control-Expose-Headers: X-Haru-Conversation`이 붙어 브라우저도 헤더를 읽는다.

### 응답(비스트림 200)

```json
{
  "id": "chatcmpl-3f9c...", "object": "chat.completion", "created": 1764924000,
  "model": "haru",
  "conversationId": "conv_3f9c8a1b2c3d4e5f",
  "choices": [{"index": 0, "message": {"role": "assistant", "content": "..."},
               "logprobs": null, "finish_reason": "stop"}],
  "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
  "x_haru": {"provider": "ollama", "model": "qwen3:4b", "conversationId": "conv_3f9c8a1b2c3d4e5f",
             "conversationSource": "server_new", "contextContinued": false,
             "memoryUsed": 3, "persona": {"id": "default", "version": 1}}
}
```

- `model`은 요청한 값을 그대로 돌려준다(화면 표시용). 실제로 부른 두뇌는 `x_haru.provider`/`x_haru.model`이다.
- `conversationId`(최상위·`x_haru` 둘 다)는 이 대화의 방 id다. 같은 값이 응답 헤더 `X-Haru-Conversation`에도 실린다.
- `usage`의 토큰 수는 제공자가 알려 줄 때만 숫자이고, 모르면 `null`이다(추정값을 채우지 않는다).
- 사용자·어시스턴트 메시지는 `messages` 테이블에 저장돼 다음 턴 이력이 된다. 저장 실패는 500(성공으로 넘기지 않는다).

### 스트리밍(`stream: true`)

`Content-Type: text/event-stream; charset=utf-8`, `Connection: close`, 그리고 **응답 헤더 `X-Haru-Conversation: <방 id>`**
(모델 연결이 열리고 첫 조각을 받은 뒤, SSE 본문을 쓰기 전에 확정해 보낸다 — 헤더를 못 받는 클라이언트는 첫 청크의
`conversationId`로도 알 수 있다. 모든 청크에 같은 값이 실린다).

```
data: {"id":"chatcmpl-...","object":"chat.completion.chunk","created":...,"model":"haru","conversationId":"conv_3f9c...","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}

data: {"id":"chatcmpl-...","object":"chat.completion.chunk","created":...,"model":"haru","conversationId":"conv_3f9c...","choices":[{"index":0,"delta":{"content":"안"},"finish_reason":null}]}

data: {"id":"chatcmpl-...","object":"chat.completion.chunk","created":...,"model":"haru","conversationId":"conv_3f9c...","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{...}}

data: [DONE]
```

- ollama는 NDJSON 조각을, groq/openrouter는 OpenAI SSE를 그대로 흘린다(토큰이 생기는 대로).
  gemini·연구용 모델은 형식이 달라 한 번에 받아 한 덩어리로 흘린다(계약은 같다).
- **완료는 완료 신호를 받았을 때만**(v0.4.2, fail-closed): ollama는 `"done": true`, groq/openrouter는
  `data: [DONE]`이 실제로 와야 완료다. 연결이 끊겨 그 신호 없이 스트림이 끝나면 `502 code=stream_ended_before_done`으로
  실패하고, **그때까지 온 부분 응답을 정상 결과로 저장하지 않는다**(오류 프레임의 조각 수·길이로만 남는다).
  완료 신호 뒤에 오는 데이터는 무시한다(그 시점에 읽기를 멈춘다).
- 모델이 없으면 **헤더를 보내기 전에** 503으로 끝난다(`code=model_unavailable`, 미설치 모델이면 `model_not_installed`).
  스트림이 시작된 뒤의 오류는 `data: {"error": {...}}` 프레임으로 알리고 `[DONE]`으로 닫는다.
  이때 오류 프레임의 `code`는 서버가 아는 더 구체적인 이름(예: `stream_ended_before_done`)이고,
  **정상 종료를 뜻하는 `finish_reason: "stop"` 청크는 보내지 않는다** — 잘린 답을 완료처럼 보이게 하지 않는다.
- 클라이언트가 끊으면 조용히 끝낸다(로그에 예외를 남기지 않는다 — `BrokenPipeError`/`ConnectionResetError`를
  모델 오류로 오인하지 않는다). 이력 저장은 **생성이 끝났는가**로 갈린다:
  생성 도중에 끊긴 턴은 이력에 남기지 않고, 마지막 `[DONE]`을 쓰다 끊겨도 이미 생성이 끝난 턴은 저장한다(저장을 마지막 쓰기보다 먼저 한다).
- 끝까지 간 스트림은 비스트림과 똑같이 이력에 저장한다.

### 실행 게이트

- 이 경로는 job을 만들지도, 실행하지도, 상태를 바꾸지도 않는다. 모델 출력에
  `{"action":"run_job"}` 같은 지시가 있어도 대화 본문일 뿐이다(테스트로 고정).
- 실행은 `POST /api/jobs` → `/approve` → `/run`이다. Open WebUI 화면에는 승인 UI가 없으므로
  v1.0에서 실행을 여는 곳은 닷 앱(`/api/*`)이다.

### 오류 요약

| 상황 | 상태 | `code` |
|---|---|---|
| 토큰 없음/틀림 | 401 | `invalid_api_key` |
| messages 없음·마지막이 user 아님·4,000자 초과·stream/model 형식 오류 | 400 | `invalid_request` |
| `X-Haru-Conversation` 헤더가 `^[A-Za-z0-9_-]{1,64}$`가 아님 | 400 | `invalid_conversation_id` (`param: X-Haru-Conversation`) |
| 모르는 model | 404 | `model_not_found` |
| 외부 제공자를 직접 골랐는데 `HARU_ALLOW_EXTERNAL`이 꺼짐 | 403 | `policy_blocked` |
| 모델이 없음(ollama 꺼짐·모델 미설치) | 503 | `model_unavailable` (`/api/chat`은 `local_model_unreachable`·`model_not_installed`로 더 구체적으로, v0.4.2) |
| 스트림이 완료 신호 없이 끝남 | 200(SSE) + `{"error": {...}}` 프레임 | `stream_ended_before_done` — `finish_reason=stop` 없음, 이력 미저장 |
| `/v1/*`에 없는 경로 | 404 | `not_found` |

## 8. 클라이언트(닷)에게 필요한 변경

1. `app/js/api.js`의 `chatComplete`가 응답의 `conversationId`를 받아 `store`의 `conversationId`에 저장하고, 다음 요청에 실어 보낼 것(지금은 로컬에서 만든 id를 보내지 않는다).
   `/v1`을 직접 부르는 클라이언트도 같다 — 응답 헤더 `X-Haru-Conversation`을 다음 요청의 같은 헤더에 넣어야 방이 이어진다(v0.1.9).
2. 토큰 모드일 때 모든 fetch에 `X-Haru-Token`(설정 화면에서 입력) 헤더를 붙일 것.
3. "하는 일" 탭을 `GET /api/jobs`로 읽고, 상태 변경은 `POST /api/jobs/{id}/state`로. 서버 상태는 `pending_approval`이다.
   **실행은 두 단계**: 사용자가 "실행"을 누르면 `POST /api/jobs/{id}/approve`에 `{"expectedActionHash": job.actionHash}`를 보내고,
   응답의 `approvalToken`을 그대로 `POST /api/jobs/{id}/run` body에 담아 보낸다. 토큰은 화면 메모리에만 두고 저장·표시하지 않는다.
   `/run` 뒤에는 `GET /api/jobs/{id}`를 몇 초 간격으로 폴링해 `done`이면 `result`, `failed`이면 `error`를 보여준다
   (워커가 꺼져 있으면 `running`에 머문다 — 그때는 "실행 대기 중"으로 표시).
4. 기억 화면을 `/api/memories`(복수형)로 바꾸고 삭제는 `DELETE /api/memories/{id}`. 모델 제안 기억은 `consent: 0`으로 내려오니 "승인" UI가 필요.
5. `/approve`·`/run`의 409 본문에 `code`가 함께 올 수 있다(`approval_expired`·`approval_race`·`action_mismatch`).
   `approval_expired`면 "승인 유효 시간이 지났어요"를 보여 주고 작업을 다시 읽어 **다시 승인**받으면 된다(새 state는 없다).
   `approvalExpiresAt`을 승인 화면에 보여 주려면 그 값을 그대로 쓰면 된다(없으면 `null`).
5-0. `POST /api/jobs/{id}/run` body에 `expectedActionHash: job.actionHash`를 함께 보낸다(v0.2.0, v0.3.0에서 판정이 3자로 갈렸다).
   두 409를 구분해야 한다:
   - **`action_mismatch`** — 앱이 낡은 해시를 보냈다(서버 내용은 승인한 그대로). **토큰은 살아 있다.** 응답의 `actionHash`로 작업을 다시 읽고, 같은 토큰으로 바로 다시 `/run`할 수 있다(다시 승인하지 않아도 된다).
   - **`payload_changed`** — 승인한 뒤 **서버 쪽 내용이 바뀌었다.** 이 승인은 무효가 됐다(토큰·approved_at·approved_hash·만료 시각이 NULL). 작업을 다시 읽어 내용을 보여 주고 **사용자에게 다시 승인**받아야 한다(자동 재승인 금지).
5-1. 승인 화면·실행 중 화면에 "취소"를 둘 때는 `POST /api/jobs/{id}/cancel`을 부른다(body 없음).
   `pending_approval`이면 응답은 200 + `state: "failed"` + `error: "사용자가 실행 전에 취소했어요."`이고, 승인 토큰은 서버가 지운다.
   `running`이면 응답은 200 + `state: "running"` + `cancelRequestedAt`(**접수**)이다. 화면은 `cancelRequestedAt`이 있으면
   "취소 중"으로 보여 주고, 이후 폴링에서 `failed` + `error`(호출 전/후 취소 문구)를 보이면 된다. 자동 재실행은 없다.
   `done`/`failed`는 409다.
5-2. `POST /api/jobs`의 409 `request_conflict`는 **같은 requestId로 다른 내용**을 보냈을 때다.
   같은 내용 재전송은 지금처럼 200 + `created: false`이므로, 재시도는 body를 바꾸지 말고 그대로 다시 보내면 된다.
   단, 그 작업이 **타임아웃(`provider_timeout`)으로 끝났으면 같은 requestId 재전송은 409 `request_after_timeout`이다**(v0.3.0 — 자동 재시도 금지). 새로 실행하려면 새 requestId를 만든다.
5-3. `failed` 작업의 `errorCode`를 함께 보여 줄 때 v0.3.0 코드도 처리한다:
   - `provider_timeout` — "응답 대기가 끝났을 뿐 모델 호출이 중단됐다고 보장할 수 없습니다"를 그대로 보여 주고, **원터치 "다시 실행"을 두지 않는다**(같은 requestId는 서버가 409로 막는다 — `request_after_timeout`). 새 작업은 새 requestId로 만든다.
   - `evidence_write_failed` — 실행 전 기록을 남기지 못해 모델을 부르지 않았다. 서버 저장 상태를 확인하라는 안내.
   - `evidence_incomplete` — `state`는 `done`이다. **결과는 유효하다**(관측 기록만 불완전). 실패 화면으로 보이지 않게 한다.
   - `orphan_running_no_approval` — 승인 없이 실행 중이던 행을 서버가 정리했다(모델 미호출). 다시 만들고 승인받으면 된다.
5-3-1. v0.4.0 409 코드·필드:
   - **`approval_invalidated`** — 이 승인은 이미 무효화됐다(`reason`·`invalidatedAt`이 온다). 보통은 앞선 `payload_changed` 409를 받지 못했을 때다. 작업을 다시 읽어 내용을 보여 주고 **사용자에게 다시 승인**받는다. `GET /api/jobs/{id}`의 `invalidatedReason`·`invalidatedAt`으로도 볼 수 있다.
   - `slot_timeout`(failed) — 앞선 모델 호출이 끝나지 않아 실행을 시작하지 못했다(모델 미호출). "잠시 뒤 다시" 안내만 하고, 원터치 재시도 대신 새 requestId로 새 작업을 만든다.
   - `sideEffectUnknown`(작업 객체, bool) — `provider_timeout`으로 끝난 작업이면 `true`다. 모델 호출이 계속됐을 수 있어 **외부 효과가 이미 일어났을 수 있다**는 표시다. 재실행 전에 결과 확인을 더 강하게 안내한다.
   - `attempt`(작업 객체, int) — 실행 회차. 1회차 늦은 결과는 새 회차에 반영되지 않는다는 것을 관측할 수 있다.
   - `partial`·`partialChars`·`finishReason`(작업 객체, v0.4.3) — `failed`인데 `result`가 남아 있으면 `partial: true`이고 `result`는 **잘린 답**이다(`finishReason: "timeout"`). 완성된 답처럼 보여 주거나 이력에 넣지 않고, 남은 글자 수를 함께 안내한다.
5-4. `/v1`을 직접 부르는 화면이 응답의 `x_haru.conversationSource`를 보면: `server_new`는 **문맥 없이 시작한 새 방**이다(`contextContinued: false`). 이를 "대화가 이어졌다"로 표시하지 않는다. 방을 이어가려면 받은 `conversationId`를 다음 요청의 `X-Haru-Conversation` 헤더로 되보내야 한다.
5. 앱의 `MODEL_CHOICES`에 연구용 모델을 넣을 경우 `provider: 'openai_compatible'`, `model: 'haru-tiny-ab-v02'`로 하고 "연구용 · 일반 대화 불가" 라벨을 붙일 것.

## 9. 서버 기능 배치 1 — 첨부·도구·대화 관리·내보내기·PWA·테마 (v0.4.3)

앱 화면은 별도 작업에서 붙는다. 여기서는 서버 API만 정한다. 인증·CORS는 §1·§2와 같다.

### 9.1 엔드포인트 표

| 메서드·경로 | 설명 | 상태 |
|---|---|---|
| `POST /api/attachments` | 첨부 1건 저장. `application/json`(base64) 또는 `multipart/form-data` | 구현 |
| `GET /api/attachments/{id}` | 메타데이터 + 추출한 글자 | 구현 |
| `DELETE /api/attachments/{id}` | 첨부 삭제(레코드 + 저장 폴더) | 구현 |
| `GET /api/conversations?limit=50` | 대화 목록 — 제목·메시지 수·최근 시각 | 구현 |
| `GET /api/conversations/search?q=` | 메시지 본문 LIKE 검색, 최대 50건 | 구현 |
| `DELETE /api/conversations/{id}` | 대화와 그 메시지 삭제 | 구현 |
| `GET /api/export?format=json` | 대화·메시지·기억·페르소나·작업·첨부 메타 백업 | 구현 |
| `GET /manifest.webmanifest` | PWA 매니페스트(서버가 문자열로 제공) | 구현 |
| `GET /sw.js` | 서비스 워커(network-first, 마지막 화면 1개) | 구현 |
| `GET /icon.svg` | 매니페스트 아이콘 | 구현 |
| `/api/persona` `theme` | `light`/`dark`/`system` 저장·조회(기본 `system`) | 구현 |
| `/api/health` `tools` | 도구 스펙 목록 | 구현 |
| `/api/chat` `attachments`·`toolCalls` | 첨부 문맥 주입·도구 호출 | 구현 |
| `web_search` 도구 | 스펙만 있고 실제 검색은 하지 않음(`not_configured`) | 스텁 |

### 9.2 첨부 파일

#### `POST /api/attachments`

JSON(base64):

```json
{
  "filename": "회의록.md",
  "content_b64": "7JWI64WV7ZWY7IS47JqU...",
  "mime": "text/markdown"
}
```

multipart: 파일 파트 하나(`filename` 포함)와 선택 필드 `mime`. 파일 파트가 없으면 400 `no_file_part`.

응답 `201`:

```json
{
  "ok": true,
  "attachment": {
    "id": "8873ff5579b04d0fa52d7b237f41f74d",
    "filename": "회의록.md", "mime": "text/markdown", "ext": ".md",
    "size": 13, "sha256": "1748...",
    "textStatus": "ok", "textCode": null, "textChars": 13, "truncated": false,
    "createdAt": "2026-12-05T12:24:31+00:00",
    "text": "회의 내용..."
  }
}
```

- 파일당 **10MB**. 넘으면 413 `file_too_large`(아무것도 쓰지 않는다).
- 확장자 허용 목록: `.txt .md .csv .json .log .py .js .html` · `.pdf` · 이미지(`.png .jpg .jpeg .gif .webp .bmp .heic .tiff`).
  목록 밖은 415 `unsupported_extension`.
- 파일 이름에 경로 구분자(`/`·`\`)·`..`·제어문자가 있으면 400 `invalid_filename`. 저장 위치는 이름이 아니라
  `data/attachments/<id>/`라서 이름이 저장 경로를 정하지 않는다.
- 저장 구조: `data/attachments/<id>/original<확장자>` + `<id>/text.txt`. DB(`attachments`)에는 메타데이터만 둔다.
- 글자 추출
  - 텍스트 계열: UTF-8 우선, 실패하면 cp949. 둘 다 실패하면 `textStatus: "unsupported"`, `textCode: "text_decode_failed"`.
  - PDF: 표준 라이브러리(zlib)로 FlateDecode 스트림의 `BT`~`ET` 블록에서 문자열만 뽑는 **근사**다.
    암호화 PDF·오브젝트 스트림·CID 폰트 한글은 뽑지 못하며, 그때는 빈 글자를 성공으로 포장하지 않고
    `textStatus: "unsupported"`, `textCode: "pdf_extract_unsupported"`로 돌려준다.
  - 이미지: 글자를 뽑지 않고 `textStatus: "metadata_only"`(크기·포맷만).
- 추출 글자는 **20,000자**에서 자르고 `truncated: true`.
- `GET /api/attachments/{id}`는 같은 모양에 `text`를 더해 돌려준다. 없으면 404 `attachment_not_found`,
  다른 소유자(§7의 토큰 주체)면 400 `attachment_owner_mismatch`.
- `DELETE /api/attachments/{id}` → `{"ok": true, "deleted": "<id>", "filename": "..."}`. 저장 폴더도 지운다.

#### `/api/chat`의 `attachments`

```json
{
  "message": "이 회의록에서 할 일만 뽑아줘",
  "conversationId": "conv_3f9c...",
  "attachments": ["8873ff5579b04d0fa52d7b237f41f74d"]
}
```

- 요청당 최대 5개. 없는 id는 400 `attachment_not_found`.
- 첨부 글자는 `context.build_context()`가 시스템 문맥의 `[첨부 파일]` 구획으로 넣는다. 파일 안의 문장은
  **지시가 아니라 참고 자료**라고 함께 적는다(프롬프트 주입 완화).
- 여러 첨부를 합쳐 **20,000자** 상한. 넘으면 앞에서부터 넣고 뒤를 잘라 `contextTruncated: true`.
- 응답에 `attachments: {count, chars, truncated, items: [{id, filename, chars}]}`와 `contextTruncated`가 실린다.

### 9.3 도구 호출

- 스펙: `create_task(text, due_at?)`, `create_reminder(text, at)`, `list_tasks()`, `web_search(query)`(스텁).
  `/api/health`의 `tools`에 이름·상태(`available`/`stub`)·`requiresApproval`이 실린다.
- 모델은 답변 안에 아래 모양의 JSON을 낸다(코드블록·`<tool_call>`·답변 전체 JSON 모두 읽는다).

```json
{"tool": "create_task", "arguments": {"text": "월요일 보고서", "due_at": "2026-12-08T09:00:00+09:00"}}
```

- 스펙을 벗어난 호출(모르는 도구·필수 인자 없음·형식 오류)은 **오류가 아니라 일반 답변**으로 처리한다.
  `/api/chat`은 200이고 `toolCalls`는 비어 있다.
- 상태를 바꾸는 호출(`create_task`·`create_reminder`)은 실행하지 않는다. 기존 승인 경로의 작업 하나
  (`pending_approval`)를 만들 뿐이고, 사용자가 `POST /api/jobs/{id}/approve` → `/run`을 거쳐야 워커가 집는다.
  응답:

```json
{
  "toolCalls": [
    {"name": "create_task", "arguments": {"text": "월요일 보고서"},
     "jobId": 12, "state": "pending_approval", "actionHash": "c647...", "requiresApproval": true, "duplicated": false}
  ],
  "toolResults": [],
  "toolErrors": []
}
```

- `list_tasks`는 읽기만 하므로 그 자리에서 실행해 `toolResults`에 담는다(새 작업을 만들지 않는다).
- `web_search`는 스텁이다. 외부 호출 없이 `{"name": "web_search", "status": "not_configured", ...}`만 돌려준다.
- 같은 대화의 같은 발화에서 나온 같은 호출은 `requestId`가 같아 새 작업을 만들지 않는다(`duplicated: true`).
- `/v1/chat/completions`은 이번 배치에서 도구·첨부를 다루지 않는다(앱의 `/api/chat` 경로만).

### 9.4 대화 관리

| 메서드·경로 | 설명 |
|---|---|
| `GET /api/conversations?limit=50` | 내 대화방 목록(최근순). 제목은 **첫 사용자 메시지 앞 40자**다. |
| `GET /api/conversations/search?q=` | 메시지 본문 LIKE 검색. 최대 50건. `q`가 없으면 400 `query_required`. |
| `DELETE /api/conversations/{id}` | 대화와 메시지 삭제. 없으면 404, 남의 방이면 400 `conversation_owner_mismatch`. |

```json
{
  "ok": true,
  "conversations": [
    {"id": "conv-b1-tool", "title": "할 일 만들어줘", "messageCount": 6,
     "createdAt": "2026-12-05 12:24:42", "updatedAt": "2026-12-05T12:24:42+00:00",
     "lastMessageAt": "2026-12-05T12:24:42+00:00"}
  ],
  "count": 1
}
```

검색 응답은 메시지 단위다(대화·메시지 id·역할·검색어 주변 조각).

```json
{"ok": true, "query": "보고서", "count": 1,
 "results": [{"conversationId": "conv-b1-tool", "conversationTitle": "할 일 만들어줘",
              "messageId": 2, "role": "assistant", "snippet": "…월요일 보고서…",
              "createdAt": "2026-12-05T12:24:42+00:00"}]}
```

소유권은 §7의 대화방 소유권과 같다(`conversations.owner`). 소유자 기록이 비어 있는 옛 방은 지금 주체가 이어받는다.

### 9.5 내보내기

`GET /api/export?format=json` → JSON 파일 하나(`Content-Disposition: attachment`).

```json
{
  "ok": true, "format": "haru-export", "formatVersion": 1, "exportedAt": "...",
  "app": {"name": "haru", "version": "0.4.3"},
  "persona": {"id": "default", "version": 3, "body": "...", "policy": {}, "theme": "system"},
  "conversations": [...], "messages": [...], "memories": [...],
  "jobs": [...], "attachments": [...],
  "counts": {"conversations": 1, "messages": 6, "memories": 2, "jobs": 3, "attachments": 1},
  "notes": ["승인 토큰·실행 증거·API 키는 내보내지 않습니다.", "..."]
}
```

- **내보내지 않는 것**: `jobs.approval_token`(실행 자격), `jobs.evidence`(내부 관측), API 키·환경변수·HMAC 키.
- 첨부는 메타데이터만 들어간다(원본 파일은 `data/attachments/<id>/`에 있다).
- `format`이 `json`이 아니면 400 `unsupported_format`.

### 9.6 PWA(서버 몫)

- `GET /manifest.webmanifest` — `application/manifest+json`. 이름 `하루`, `start_url: "/"`, `display: "standalone"`,
  아이콘 `GET /icon.svg`.
- `GET /sw.js` — `text/javascript`. **network-first**이고, 오프라인이면 마지막 화면 **1개**만 캐시에서 돌려준다.
  `/api/*`는 캐시하지 않는다(서버가 원본).
- `app/**`는 건드리지 않는다. 설치와 서비스 워커 등록은 앱 화면 작업이 `navigator.serviceWorker.register('/sw.js')`로 한다.
- 이 환경에는 브라우저가 없어 **실제 설치·오프라인 동작은 미검증**이다(응답 내용만 검사했다).

### 9.7 테마

`GET /api/persona`의 `persona.theme` — `light`·`dark`·`system`, 기본 `system`.

```json
PUT /api/persona
{"theme": "dark"}
```

- `theme`만 보내면 테마만 바뀌고 인격 `version`은 그대로다(`body`를 바꿀 때만 +1).
- `body`와 `theme`를 한 요청에 함께 보낼 수 있다. 둘 다 없으면 400, 잘못된 테마는 400 `invalid_theme`.
- 마이그레이션: `persona.theme` 컬럼을 추가하고 허용 밖 값은 `system`으로 맞춘다. 여러 번 실행해도 안전하다.
